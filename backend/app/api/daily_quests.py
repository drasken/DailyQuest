from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.main_quests import create_daily_quest, week_gold_coins_so_far
from app.core import rules
from app.db import get_db
from app.models.character import Character
from app.models.daily_quest import DailyQuest
from app.models.main_quest import MainQuest
from app.models.sub_quest_result import SubQuestResult
from app.models.task import Task
from app.models.user import User
from app.schemas import (
    CloseDayResult,
    DailyQuestOut,
    DailyQuestUpdate,
    MainQuestResultOut,
    SubQuestResultOut,
    TaskOut,
    TaskUpdate,
)

router = APIRouter(prefix="/api", tags=["daily-quests"])


def _owned_task(db: Session, task_id: str, user: User) -> Task:
    task = (
        db.query(Task)
        .join(DailyQuest, Task.daily_quest_id == DailyQuest.id)
        .join(MainQuest, DailyQuest.main_quest_id == MainQuest.id)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(Task.id == task_id, Character.user_id == user.id)
        .first()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _owned_open_daily_quest(db: Session, daily_quest_id: str, user: User) -> DailyQuest:
    daily_quest = (
        db.query(DailyQuest)
        .join(MainQuest, DailyQuest.main_quest_id == MainQuest.id)
        .join(Character, MainQuest.character_id == Character.id)
        .filter(DailyQuest.id == daily_quest_id, Character.user_id == user.id)
        .first()
    )
    if daily_quest is None:
        raise HTTPException(status_code=404, detail="Daily Quest not found")
    if daily_quest.status != "open":
        raise HTTPException(status_code=409, detail="Daily Quest is already closed")
    return daily_quest


def _recent_perfect_day_proxies(db: Session, main_quest_id: str, day_number: int, limit: int) -> list[int]:
    """Proxy for prior closed days' completed-task counts, oldest first.

    We don't persist the raw completed-task count, but 3 Gold Coins is only
    ever awarded for a 10/10 day (rules.close_daily_quest), so
    gold_coins_earned == 3 is an exact stand-in for "this day was perfect"
    for the heal-streak check.
    """
    rows = (
        db.query(DailyQuest)
        .filter(
            DailyQuest.main_quest_id == main_quest_id,
            DailyQuest.day_number < day_number,
            DailyQuest.status == "closed",
        )
        .order_by(DailyQuest.day_number.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    return [rules.TASKS_PER_DAILY_QUEST if row.gold_coins_earned == 3 else 0 for row in rows]


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(
    task_id: str,
    payload: TaskUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = _owned_task(db, task_id, user)
    if task.daily_quest.status != "open":
        raise HTTPException(status_code=409, detail="Daily Quest is already closed")
    if payload.text is not None:
        task.text = payload.text
    if payload.completed is not None:
        task.completed = payload.completed
    db.commit()
    db.refresh(task)
    return task


@router.patch("/daily-quests/{daily_quest_id}", response_model=DailyQuestOut)
def update_daily_quest(
    daily_quest_id: str,
    payload: DailyQuestUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    daily_quest = _owned_open_daily_quest(db, daily_quest_id, user)
    daily_quest.mission_text = payload.mission_text
    db.commit()
    db.refresh(daily_quest)
    return daily_quest


@router.post("/daily-quests/{daily_quest_id}/close", response_model=CloseDayResult)
def close_daily_quest(
    daily_quest_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    daily_quest = _owned_open_daily_quest(db, daily_quest_id, user)
    main_quest = daily_quest.main_quest
    character = main_quest.character

    tasks_completed = sum(1 for t in daily_quest.tasks if t.completed)
    daily_result = rules.close_daily_quest(tasks_completed)

    daily_quest.gold_coins_earned = daily_result.gold_coins_earned
    daily_quest.hp_damage_taken = daily_result.hp_damage_taken
    daily_quest.status = "closed"
    if daily_result.hp_damage_taken:
        character.hp += 1
    db.flush()

    dead = rules.is_dead(character.hp)

    sub_quest_result_out = None
    main_quest_result_out = None
    next_daily_quest = None

    if dead:
        # Chapter 3, rule 6: 3 accumulated HP damage ends the Main Quest
        # immediately — no weekly/end-of-quest procedure runs for this day.
        main_quest.status = "failed"
    else:
        if rules.is_sub_quest_boundary(daily_quest.day_number):
            gold_sum = week_gold_coins_so_far(db, main_quest.id, daily_quest.day_number) + daily_result.gold_coins_earned
            recent = _recent_perfect_day_proxies(db, main_quest.id, daily_quest.day_number, limit=2)
            recent.append(tasks_completed)
            sub_result = rules.close_sub_quest(gold_sum, recent)

            if sub_result.hp_healed:
                character.hp = max(0, character.hp - 1)

            week_number = daily_quest.day_number // rules.DAILY_QUESTS_PER_SUB_QUEST
            sub_quest_row = SubQuestResult(
                main_quest_id=main_quest.id,
                week_number=week_number,
                gold_coins_sum=gold_sum,
                platinum_coins_earned=sub_result.platinum_coins_earned,
                hp_healed=sub_result.hp_healed,
            )
            db.add(sub_quest_row)
            db.flush()
            sub_quest_result_out = SubQuestResultOut.model_validate(sub_quest_row)

        if rules.is_main_quest_end(daily_quest.day_number):
            total_platinum = (
                db.query(SubQuestResult)
                .filter(SubQuestResult.main_quest_id == main_quest.id)
                .with_entities(SubQuestResult.platinum_coins_earned)
                .all()
            )
            total_platinum = sum(p for (p,) in total_platinum)
            end_result = rules.close_main_quest(total_platinum)
            main_quest.status = "completed" if end_result.success else "failed"
            if end_result.leveled_up:
                character.level += 1
            main_quest_result_out = MainQuestResultOut(
                success=end_result.success,
                leveled_up=end_result.leveled_up,
                award=end_result.award,
            )
        else:
            mission_text = daily_quest.mission_text if daily_result.hp_damage_taken else ""
            task_texts = [t.text for t in daily_quest.tasks]
            next_daily_quest = create_daily_quest(
                db,
                main_quest.id,
                day_number=daily_quest.day_number + 1,
                mission_text=mission_text,
                task_texts=task_texts,
            )

    db.commit()
    db.refresh(daily_quest)
    db.refresh(character)
    if next_daily_quest is not None:
        db.refresh(next_daily_quest)

    return CloseDayResult(
        daily_quest=daily_quest,
        gold_coins_earned=daily_result.gold_coins_earned,
        hp_damage_taken=daily_result.hp_damage_taken,
        character_hp=character.hp,
        is_dead=dead,
        sub_quest_result=sub_quest_result_out,
        main_quest_result=main_quest_result_out,
        next_daily_quest=next_daily_quest,
    )

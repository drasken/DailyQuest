"""Pydantic request/response models for the API layer.

Kept separate from the SQLAlchemy models in app/models/ (ORM mapping only).
Single module for now; split into a package if it grows unwieldy.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    text: str
    completed: bool
    position: int


class TaskUpdate(BaseModel):
    text: str | None = Field(None, max_length=255)
    completed: bool | None = None


class CharacterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    level: int
    hp: int


class MainQuestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    objective: str
    major_award: str
    minor_award: str
    start_date: date
    status: str


class MainQuestCreate(BaseModel):
    character_name: str = Field(..., min_length=1, max_length=100)
    character_description: str = Field("", max_length=1000)
    objective: str = Field(..., min_length=1, max_length=1000)
    major_award: str = Field(..., min_length=1, max_length=255)
    minor_award: str = Field(..., min_length=1, max_length=255)


class DailyQuestUpdate(BaseModel):
    mission_text: str = Field("", max_length=2000)


class DailyQuestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    day_number: int
    date: date
    mission_text: str
    gold_coins_earned: int
    hp_damage_taken: bool
    status: str
    tasks: list[TaskOut]


class ActiveQuestOut(BaseModel):
    character: CharacterOut
    main_quest: MainQuestOut
    daily_quest: DailyQuestOut | None
    current_week_gold_coins: int


class SubQuestResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    week_number: int
    gold_coins_sum: int
    platinum_coins_earned: int
    hp_healed: bool


class MainQuestResultOut(BaseModel):
    success: bool
    leveled_up: bool
    award: str | None


class CloseDayResult(BaseModel):
    daily_quest: DailyQuestOut
    gold_coins_earned: int
    hp_damage_taken: bool
    character_hp: int
    is_dead: bool
    sub_quest_result: SubQuestResultOut | None
    main_quest_result: MainQuestResultOut | None
    next_daily_quest: DailyQuestOut | None


class LogOut(BaseModel):
    daily_quests: list[DailyQuestOut]
    sub_quest_results: list[SubQuestResultOut]
    main_quests: list[MainQuestOut]

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    """Base model for Encore Decks API objects."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class CardLocale(ApiModel):
    attributes: list[str]
    ability: list[str]
    flavor: str | None
    name: str | None = None
    source: str | None = None


class Card(ApiModel):
    locale: dict[str, CardLocale]
    id: str | None
    game: str
    series: str
    equivalent_card: str | None = Field(alias="equivilantcard")
    locked: bool
    trigger: list[str]
    army_count: int = Field(alias="armycount")
    expansion: str | int | None
    database_id: str = Field(alias="_id")
    set: str
    side: str
    release: str
    colour: str
    level: int
    cost: int
    power: int
    soul: int
    rarity: str
    card_code: str = Field(alias="cardcode")
    sid: str
    lang: str
    card_type: str = Field(alias="cardtype")
    image_path: str = Field(alias="imagepath")
    version: int | None = Field(default=None, alias="__v")
    name: str | None = None
    ability: list[str] | None = None
    attributes: list[str] | None = None


class CardSet(ApiModel):
    game: str
    enabled: bool
    expansions: list[str | int]
    database_id: str = Field(alias="_id")
    set: str
    side: str
    release: str
    name: str
    lang: str
    hash: str
    version: int | None = Field(default=None, alias="__v")


class DeckUser(ApiModel):
    database_id: str = Field(alias="_id")
    name: str


class DeckResponse(ApiModel):
    description: str
    valid: bool
    cards: list[Card]
    sets: list[CardSet]
    neo_fail: str | None
    private: bool
    views: int
    attributes: list[str]
    triggers: list[str]
    favorite_count: int = Field(alias="favoritecount")
    my_favorite: bool = Field(alias="myfavorite")
    name: str
    user: DeckUser = Field(alias="userid")
    deck_id: str = Field(alias="deckid")
    date_modified: datetime = Field(alias="datemodified")

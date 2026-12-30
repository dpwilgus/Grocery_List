from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .models import Item


@dataclass(frozen=True)
class Recipe:
    name: str
    minutes: int
    servings: int
    tags: tuple[str, ...]
    ingredients: tuple[Item, ...]
    steps: tuple[str, ...]


def ingredient(key, name, quantity, unit, perishable=True):
    return Item(key, name, Decimal(str(quantity)), unit, perishable)


RECIPES = {
    "lemon-chicken": Recipe("Lemon-herb chicken, quinoa and broccoli", 35, 2, ("high-protein",), (
        ingredient("chicken-breast", "Chicken breast", 12, "oz"),
        ingredient("quinoa", "Dry quinoa", 5, "oz", False),
        ingredient("broccoli", "Broccoli", 12, "oz"),
        ingredient("lemon", "Lemon", 1, "each"),
    ), (
        "Cook quinoa following its package instructions.",
        "Season chicken with lemon, pepper, garlic and a little olive oil; cook to 165°F.",
        "Roast or steam broccoli. Serve chicken and broccoli over quinoa."
    )),
    "chickpea-bowls": Recipe("Roasted chickpea and sweet potato bowls", 35, 2, ("vegetarian", "plant-based"), (
        ingredient("chickpeas", "Canned chickpeas", 15, "oz", False),
        ingredient("sweet-potatoes", "Sweet potatoes", 16, "oz"),
        ingredient("quinoa", "Dry quinoa", 5, "oz", False),
        ingredient("spinach", "Baby spinach", 4, "oz"),
        ingredient("lemon", "Lemon", 1, "each"),
    ), (
        "Rinse chickpeas and cube the sweet potatoes; toss with olive oil, cumin and paprika.",
        "Roast at 425°F until tender and lightly crisp, about 25 minutes.",
        "Serve with cooked quinoa, spinach and a squeeze of lemon."
    )),
    "salmon-tacos": Recipe("Salmon tacos with cabbage and lime", 25, 2, ("high-protein",), (
        ingredient("salmon", "Salmon fillets", 12, "oz"),
        ingredient("corn-tortillas", "Corn tortillas", 6, "each", False),
        ingredient("cabbage", "Cabbage", 8, "oz"),
        ingredient("lime", "Lime", 1, "each"),
        ingredient("black-beans", "Canned black beans", 15, "oz", False),
    ), (
        "Season salmon with paprika, cumin and lime; cook to 145°F.",
        "Toss shredded cabbage with lime and a pinch of salt; warm tortillas and beans.",
        "Flake salmon into tortillas and add cabbage; serve with black beans."
    )),
}


def meal_list(ids: list[str], servings: int) -> list[Item]:
    if type(servings) is not int or not 1 <= servings <= 24:
        raise ValueError("Servings must be 1–24 per recipe")
    totals: dict[str, Item] = {}
    for recipe_id in ids:
        recipe = RECIPES[recipe_id]
        for ingredient in recipe.ingredients:
            quantity = ingredient.quantity * servings / recipe.servings
            old = totals.get(ingredient.key)
            if old and (old.unit, old.perishable) != (ingredient.unit, ingredient.perishable):
                raise ValueError(f"Incompatible units for {ingredient.key}")
            totals[ingredient.key] = Item(ingredient.key, ingredient.name, quantity + (old.quantity if old else 0),
                                          ingredient.unit, ingredient.perishable)
    return list(totals.values())

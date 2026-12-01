import argparse
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from card_renderers import DEFAULT_TEXT_SIZE, MAX_TEXT_SIZE
from client import EncoreClient
from rendering import EnglishCardRenderer


def positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not 0 < number <= MAX_TEXT_SIZE:
        raise argparse.ArgumentTypeError(
            f"must be greater than 0 and at most {MAX_TEXT_SIZE:g}"
        )
    return number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render English Weiss Schwarz cards")
    parser.add_argument(
        "--text-size",
        type=positive_float,
        default=DEFAULT_TEXT_SIZE,
        help=(
            f"preferred rendered text size (default: {DEFAULT_TEXT_SIZE:g}; "
            "try 0.4 to 0.7)"
        ),
    )
    parser.add_argument("deck_id")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env.local")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    client = EncoreClient()
    renderer = EnglishCardRenderer(text_size=args.text_size)

    deck = client.get_deck(args.deck_id)
    unique_cards = list({card.database_id: card for card in deck.cards}.values())
    for card in unique_cards:
        source_image = client.get_image(card)
        _ = renderer.render(card, source_image)
        print(f"Rendered {card.card_code}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

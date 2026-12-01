import argparse
import re
import sys

from client import EncoreClient


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export an Encore deck as one card code per line."
    )
    parser.add_argument("deck_id", help="Encore Decks deck ID")
    parser.add_argument(
        "--cache-dir",
        default="cache",
        help="download cache directory (default: cache)",
    )
    args = parser.parse_args()

    deck = EncoreClient(cache_dir=args.cache_dir).get_deck(args.deck_id)
    for card in deck.cards:
        card_code = re.sub(r"-([A-Z]*?)E(?=\d)", r"-\1", card.card_code)
        print(card_code)
    return 0


if __name__ == "__main__":
    sys.exit(main())

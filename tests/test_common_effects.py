import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from common_effects import CommonEffects  # noqa: E402


class CommonEffectsTests(unittest.TestCase):
    def test_multiple_text_lines_and_final_definition_are_preserved(self) -> None:
        effects = CommonEffects.parse(
            '\ufeff// Reference\nDefine: DoorClimax\n'
            'Text <sprite name="mini_door"/> Trigger text.\n'
            'Cont: GiveAll\n{\nGainPower 1000\n}\n'
            'Text Cont: All characters get +1000 power.\n'
            'Define: HandEncore\nText Auto: ENCORE [Discard a character]\n'
        )
        self.assertEqual(effects.resolve("*DoorClimax"), (
            '<sprite name="mini_door"/> Trigger text.',
            'Cont: All characters get +1000 power.',
        ))
        self.assertEqual(effects.resolve("*HandEncore"), (
            'Auto: ENCORE [Discard a character]',
        ))

    def test_parameters_and_trait_alternatives_are_substituted(self) -> None:
        effects = CommonEffects.parse(
            'Define: GlobalPower(POWER,TRAITLIST)\n'
            'Text Cont: Other $TRAITLIST characters get +POWER power.\n'
        )
        self.assertEqual(effects.resolve('*GlobalPower(500,Defense Force|Kaiju)'), (
            'Cont: Other <Defense Force> or <Kaiju> characters get +500 power.',
        ))
        self.assertEqual(effects.resolve('*GlobalPower(500,Any)'), (
            'Cont: Other  characters get +500 power.',
        ))

    def test_escaped_commas_in_names_do_not_split_arguments(self) -> None:
        effects = CommonEffects.parse(
            'Define: BondDiscard(CARDNAME)\nText Auto: BOND/ "CARDNAME".\n'
        )
        for escape in ('\\', '\\\\'):
            with self.subTest(escape=escape):
                self.assertEqual(effects.resolve(
                    f'*BondDiscard(Full of enthusiasm{escape}, Kafka Hibino)'
                ), ('Auto: BOND/ "Full of enthusiasm, Kafka Hibino".',))

    def test_name_lists_are_readable_and_substitution_does_not_recurse(self) -> None:
        effects = CommonEffects.parse(
            'Define: Bond(CARDNAME,POWER)\n'
            'Text "CARDNAME" gets +POWER power.\n'
        )
        self.assertEqual(effects.resolve('*Bond(POWER|Other Name,500)'), (
            '"POWER" or "Other Name" gets +500 power.',
        ))

    def test_nested_text_is_covered_by_enclosing_ability(self) -> None:
        effects = CommonEffects.parse(
            'Define: Effect\nAuto: OnPlay\n{\nGainEffect\n{\n'
            'Text Auto: Granted text.\n}\n}\n'
            'Text: Auto: Gain the granted ability.\n'
        )
        self.assertEqual(effects.resolve('*Effect'), (
            'Auto: Gain the granted ability.',
        ))

    def test_unresolvable_references_return_none(self) -> None:
        effects = CommonEffects.parse(
            'Define: Effect(POWER)\nText +POWER power.\n'
            'Define: ScriptOnly\nDrawCard\n'
        )
        for reference in (
            '*Missing', '*Effect', '*Effect(500,1000)', '*Effect(', '*ScriptOnly'
        ):
            with self.subTest(reference=reference):
                self.assertIsNone(effects.resolve(reference))

    def test_invalid_reference_files_are_rejected(self) -> None:
        for text in ('', 'not definitions', 'Define: Invalid header!'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    CommonEffects.parse(text)


if __name__ == "__main__":
    unittest.main()

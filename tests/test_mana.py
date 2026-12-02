"""Tests for mana_symbols (HTML template helper)."""

from mtg.images import mana_symbols


class TestManaSymbols:
    def test_empty(self):
        assert mana_symbols("") == ""
        assert mana_symbols(None) == ""

    def test_single_symbol(self):
        result = mana_symbols("{W}")
        assert 'ms-w' in result
        assert '{W}' not in result

    def test_multiple_symbols(self):
        result = mana_symbols("{1}{W}{U}")
        assert 'ms-1' in result
        assert 'ms-w' in result
        assert 'ms-u' in result

    def test_hybrid(self):
        result = mana_symbols("{W/U}")
        assert 'ms-wu' in result
        # mana-font needs ms-cost to combine the two half-glyphs into one
        # symbol; without it a hybrid cost renders as two full symbols.
        assert 'ms-cost' in result

    def test_hybrid_cost_has_one_symbol_per_pip(self):
        result = mana_symbols("{1}{W/B}{W/B}")
        assert result.count("<i ") == 3
        assert 'ms-cost ms-wb' in result

    def test_phyrexian(self):
        result = mana_symbols("{W/P}")
        assert 'ms-wp' in result

    def test_generic(self):
        result = mana_symbols("{X}")
        assert 'ms-x' in result
        result = mana_symbols("{10}")
        assert 'ms-10' in result

    def test_tap_symbol(self):
        result = mana_symbols("{T}")
        assert 'ms-tap' in result

    def test_energy(self):
        result = mana_symbols("{E}")
        assert 'ms-e' in result

    def test_mixed_known_and_generic(self):
        result = mana_symbols("{2}{G}{G}")
        assert 'ms-2' in result
        assert 'ms-g' in result

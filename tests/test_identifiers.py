from app.core.identifiers import (
    is_valid_institutional_identifier,
    normalize_institutional_identifier,
)


def test_normalize_recorta_solo_extremos():
    assert normalize_institutional_identifier('234234234') == '234234234'
    assert normalize_institutional_identifier('   234234234') == '234234234'
    assert normalize_institutional_identifier('234234234   ') == '234234234'
    assert normalize_institutional_identifier('\t234234234\n') == '234234234'
    assert normalize_institutional_identifier(' 00-7A ') == '00-7A'
    assert normalize_institutional_identifier('  12 34  ') == '12 34'


def test_vacio_es_invalido():
    assert not is_valid_institutional_identifier(None)
    assert not is_valid_institutional_identifier('   ')
    assert is_valid_institutional_identifier('1')
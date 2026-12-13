"""Métricas descritivas da avaliação do Comitê ad hoc (Spec 056, R8).

`compute_metrics` é pura: recebe as linhas com os números dos rótulos e as
colunas do template e devolve as entradas por coluna numérica e
substância, sem banco.
"""

from types import SimpleNamespace

from pivma.core.services.conclusion.adhoc_evaluation import compute_metrics

DECIMAL = SimpleNamespace(key='viabilidade', column_type='decimal', position=1)


def _rows(laboratory, substance, values, key='viabilidade'):
    return [
        {'laboratory': laboratory, 'substance': substance, 'values': {key: v}}
        for v in values
    ]


def _entry(entries, substance):
    return next(e for e in entries if e['substance'] == substance)


def test_reference_set_matches_hand_calculation():
    """SC-005. Cálculo à mão, desvio amostral (n - 1):

    Substância #1: lab 1 = 10, 12, 14 (média 12, sd 2, CV 2/12 = 16,6667%);
    lab 2 = 11, 13, 18 (média 14, sd raiz(26/2) = 3,605551, CV 25,753938%).
    Entre laboratórios: médias 12 e 14, média 13, sd raiz(2) = 1,414214,
    CV 10,878566%.
    Substância #2: lab 1 = 0,5, 0,7, 0,6 (média 0,6, sd 0,1, CV 16,6667%);
    lab 2 = 0,9 três vezes (sd 0, CV 0). Entre laboratórios: média 0,75,
    sd raiz(2 x 0,15²) = 0,212132, CV 28,284271%.
    """
    rows = [
        *_rows(1, 1, ['10', '12', '14']),
        *_rows(2, 1, ['11', '13', '18']),
        *_rows(1, 2, ['0.5', '0.7', '0.6']),
        *_rows(2, 2, ['0.9', '0.9', '0.9']),
    ]

    entries = compute_metrics(rows, [DECIMAL])

    assert entries == [
        {
            'column': 'viabilidade',
            'substance': 'Substância #1',
            'laboratories': [
                {
                    'laboratory': 'Laboratório Cego #1',
                    'n': 3,
                    'mean': 12.0,
                    'sd': 2.0,
                    'cv_percent': 16.666667,
                },
                {
                    'laboratory': 'Laboratório Cego #2',
                    'n': 3,
                    'mean': 14.0,
                    'sd': 3.605551,
                    'cv_percent': 25.753938,
                },
            ],
            'interlaboratory': {
                'laboratory_count': 2,
                'mean': 13.0,
                'sd': 1.414214,
                'cv_percent': 10.878566,
            },
        },
        {
            'column': 'viabilidade',
            'substance': 'Substância #2',
            'laboratories': [
                {
                    'laboratory': 'Laboratório Cego #1',
                    'n': 3,
                    'mean': 0.6,
                    'sd': 0.1,
                    'cv_percent': 16.666667,
                },
                {
                    'laboratory': 'Laboratório Cego #2',
                    'n': 3,
                    'mean': 0.9,
                    'sd': 0.0,
                    'cv_percent': 0.0,
                },
            ],
            'interlaboratory': {
                'laboratory_count': 2,
                'mean': 0.75,
                'sd': 0.212132,
                'cv_percent': 28.284271,
            },
        },
    ]


def test_single_measure_has_no_sd_nor_cv():
    [entry] = compute_metrics(_rows(1, 1, ['7.5']), [DECIMAL])

    assert entry['laboratories'] == [
        {
            'laboratory': 'Laboratório Cego #1',
            'n': 1,
            'mean': 7.5,
            'sd': None,
            'cv_percent': None,
        }
    ]


def test_zero_mean_has_sd_and_no_cv():
    [entry] = compute_metrics(_rows(1, 1, ['-1', '1']), [DECIMAL])

    [lab] = entry['laboratories']
    assert lab['mean'] == 0
    assert lab['sd'] == 1.414214  # noqa: PLR2004
    assert lab['cv_percent'] is None


def test_negative_mean_uses_absolute_value_in_cv():
    # média -2, sd 1: CV 1 / |-2| = 50%.
    [entry] = compute_metrics(_rows(1, 1, ['-1', '-2', '-3']), [DECIMAL])

    [lab] = entry['laboratories']
    assert lab['mean'] == -2  # noqa: PLR2004
    assert lab['cv_percent'] == 50.0  # noqa: PLR2004


def test_single_laboratory_has_no_interlaboratory_sd():
    [entry] = compute_metrics(_rows(1, 1, ['1', '3']), [DECIMAL])

    assert entry['interlaboratory'] == {
        'laboratory_count': 1,
        'mean': 2.0,
        'sd': None,
        'cv_percent': None,
    }


def test_empty_cells_are_left_out():
    rows = [
        *_rows(1, 1, ['2', None, '4']),
        # O laboratório 2 não tem valor da coluna para a substância.
        *_rows(2, 1, [None, None]),
        # Nenhum laboratório tem valor para a substância 2.
        *_rows(1, 2, [None]),
    ]

    [entry] = compute_metrics(rows, [DECIMAL])

    assert entry['substance'] == 'Substância #1'
    assert [lab['laboratory'] for lab in entry['laboratories']] == [
        'Laboratório Cego #1'
    ]
    assert entry['laboratories'][0]['n'] == 2  # noqa: PLR2004
    assert entry['interlaboratory']['laboratory_count'] == 1


def test_integer_column_counts_and_other_types_do_not():
    columns = [
        SimpleNamespace(key='contagem', column_type='integer', position=1),
        SimpleNamespace(key='nota', column_type='text', position=2),
        SimpleNamespace(key='lida_em', column_type='date', position=3),
        SimpleNamespace(key='aspecto', column_type='select', position=4),
    ]
    rows = [
        {
            'laboratory': 1,
            'substance': 1,
            'values': {
                'contagem': value,
                'nota': 'ok',
                'lida_em': '2026-12-01',
                'aspecto': 'Turvo',
            },
        }
        for value in (4, 6)
    ]

    entries = compute_metrics(rows, columns)

    assert [e['column'] for e in entries] == ['contagem']
    assert entries[0]['laboratories'][0]['mean'] == 5.0  # noqa: PLR2004


def test_substance_missing_in_a_laboratory_uses_only_the_others():
    rows = [
        *_rows(1, 1, ['10']),
        *_rows(2, 1, ['20']),
        *_rows(3, 1, ['30']),
        *_rows(1, 2, ['5']),
        *_rows(3, 2, ['7']),
    ]

    entry = _entry(compute_metrics(rows, [DECIMAL]), 'Substância #2')

    assert [lab['laboratory'] for lab in entry['laboratories']] == [
        'Laboratório Cego #1',
        'Laboratório Cego #3',
    ]
    assert entry['interlaboratory']['laboratory_count'] == 2  # noqa: PLR2004
    assert entry['interlaboratory']['mean'] == 6.0  # noqa: PLR2004


def test_order_and_rounding():
    columns = [
        SimpleNamespace(key='segunda', column_type='decimal', position=2),
        SimpleNamespace(key='primeira', column_type='decimal', position=1),
    ]
    rows = [
        {
            'laboratory': lab,
            'substance': substance,
            'values': {'primeira': '1', 'segunda': '1'},
        }
        for lab in (2, 1)
        for substance in (2, 1)
    ]

    entries = compute_metrics(rows, columns)

    assert [(e['column'], e['substance']) for e in entries] == [
        ('primeira', 'Substância #1'),
        ('primeira', 'Substância #2'),
        ('segunda', 'Substância #1'),
        ('segunda', 'Substância #2'),
    ]
    assert [lab['laboratory'] for lab in entries[0]['laboratories']] == [
        'Laboratório Cego #1',
        'Laboratório Cego #2',
    ]
    # Empate na sétima casa: ROUND_HALF_EVEN arredonda para o par.
    [down] = compute_metrics(_rows(1, 1, ['1.0000005']), [DECIMAL])
    [up] = compute_metrics(_rows(1, 1, ['1.0000015']), [DECIMAL])
    assert down['laboratories'][0]['mean'] == 1.0
    assert up['laboratories'][0]['mean'] == 1.000002  # noqa: PLR2004


def test_large_decimal_keeps_six_places():
    """10²² tem 23 dígitos inteiros: com as seis casas, passa dos 28 da
    precisão padrão do `Decimal`, e o relatório não pode cair."""
    big = '1' + '0' * 22
    rows = [*_rows(1, 1, [big, big]), *_rows(2, 1, [big])]

    [entry] = compute_metrics(rows, [DECIMAL])

    first = entry['laboratories'][0]
    assert (first['n'], first['mean'], first['sd']) == (2, 1e22, 0.0)
    assert entry['interlaboratory']['mean'] == 1e22  # noqa: PLR2004


def test_statistic_past_the_float_range_is_null():
    """A coleta aceita decimais de qualquer tamanho; o JSON numérico, não."""
    huge = '1' + '0' * 400
    rows = [*_rows(1, 1, [huge, '0']), *_rows(2, 1, ['1'])]

    [entry] = compute_metrics(rows, [DECIMAL])

    first, second = entry['laboratories']
    assert (first['mean'], first['sd'], first['cv_percent']) == (
        None,
        None,
        141.421356,
    )
    assert second['mean'] == 1.0
    assert entry['interlaboratory']['mean'] is None

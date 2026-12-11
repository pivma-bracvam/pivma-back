"""Leitura e validação do arquivo de resultados (Spec 055, R7 e R8).

Um teste por caso de leitura e por código de erro, sem banco nem HTTP.
"""

from datetime import date, datetime
from uuid import uuid4

import openpyxl.xml
import pytest

from pivma.core.database.models import CollectionTemplateColumn
from pivma.core.process_engine import ValidationError
from pivma.core.results_service import (
    MAX_PREVIEW_ERRORS,
    MAX_RESULT_ROWS,
    parse_results_file,
    validate_results,
)
from tests.factories.bench_closure_factory import csv_bytes, xlsx_bytes

RESERVED = ['codigo_amostra', 'experimento', 'replica']
TEMPLATE_ID = uuid4()
COLUMNS = [
    CollectionTemplateColumn(
        collection_template_id=TEMPLATE_ID,
        label='Observação',
        key='observacao',
        column_type='text',
        position=1,
        required=False,
        options=None,
    ),
    CollectionTemplateColumn(
        collection_template_id=TEMPLATE_ID,
        label='Contagem',
        key='contagem',
        column_type='integer',
        position=2,
        required=False,
        options=None,
    ),
    CollectionTemplateColumn(
        collection_template_id=TEMPLATE_ID,
        label='Absorbância',
        key='absorbancia',
        column_type='decimal',
        position=3,
        required=True,
        options=None,
    ),
    CollectionTemplateColumn(
        collection_template_id=TEMPLATE_ID,
        label='Data da leitura',
        key='data_leitura',
        column_type='date',
        position=4,
        required=False,
        options=None,
    ),
    CollectionTemplateColumn(
        collection_template_id=TEMPLATE_ID,
        label='Aspecto',
        key='aspecto',
        column_type='select',
        position=5,
        required=False,
        options=['Límpido', 'Turvo'],
    ),
]
HEADER = [*RESERVED, *(c.key for c in COLUMNS)]
CODE, OTHER = 'K7Q2M9XA', 'P4R8T2WZ'
SECRET = 'valor-sigiloso-123'


def _row(code=CODE, experiment='1', replicate='1', **values):
    cells = {
        'observacao': 'Leitura ok',
        'contagem': '7',
        'absorbancia': '0.153',
        'data_leitura': '2026-12-01',
        'aspecto': 'Límpido',
        **values,
    }
    return [code, experiment, replicate, *(cells[c.key] for c in COLUMNS)]


def _full(code=CODE, **values):
    """Linhas de um código com 1 experimento e 1 réplica."""
    return [_row(code, **values)]


def _validate(rows, *, header=HEADER, codes=(CODE,), mins=(1, 1)):
    numbered = [(line, row) for line, row in enumerate(rows, start=2)]
    return validate_results(header, numbered, COLUMNS, codes, *mins)


def _codes(errors):
    return [(e['line'], e['column'], e['code']) for e in errors]


def _write(tmp_path, content: bytes, extension='csv'):
    path = tmp_path / f'resultados.{extension}'
    path.write_bytes(content)
    return path


# ---------------------------------------------------------------------------
# Leitura (T030)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('encoding', ['utf-8-sig', 'utf-8', 'latin-1'])
def test_csv_encodings_read_the_same_text(tmp_path, encoding):
    path = _write(
        tmp_path,
        csv_bytes(HEADER, [_row(aspecto='Límpido')], encoding=encoding),
    )

    header, rows = parse_results_file(path, 'csv')

    assert header == HEADER
    assert rows[0][1][-1] == 'Límpido'


@pytest.mark.parametrize('sep', [';', ','])
def test_csv_separator_comes_from_the_header(tmp_path, sep):
    path = _write(
        tmp_path, csv_bytes(HEADER, [_row(absorbancia='0,5')], sep=sep)
    )

    header, rows = parse_results_file(path, 'csv')

    assert header == HEADER
    assert rows == [(2, _row(absorbancia='0,5'))]


def test_blank_lines_are_skipped_keeping_the_numbering(tmp_path):
    content = csv_bytes(HEADER, [_row(), [''] * len(HEADER), [], _row(OTHER)])

    _, rows = parse_results_file(_write(tmp_path, content), 'csv')

    assert [line for line, _ in rows] == [2, 5]


def test_line_is_where_the_record_starts_after_a_multiline_cell(tmp_path):
    # A observação entre aspas ocupa as linhas 2 e 3 do arquivo; o registro
    # seguinte começa na linha 4, que é a que o laboratório procura.
    content = csv_bytes(HEADER, [_row(observacao='Leitura\nrepetida'), _row()])

    _, rows = parse_results_file(_write(tmp_path, content), 'csv')

    assert [line for line, _ in rows] == [2, 4]


def test_xlsx_reads_like_the_equivalent_csv(tmp_path):
    rows = [_row(), _row(OTHER)]
    csv_path = _write(tmp_path, csv_bytes(HEADER, rows))
    xlsx_path = _write(tmp_path, xlsx_bytes(HEADER, rows), 'xlsx')

    assert parse_results_file(xlsx_path, 'xlsx') == parse_results_file(
        csv_path, 'csv'
    )


def test_xlsx_date_cell_becomes_iso_date(tmp_path):
    rows = [_row(data_leitura=datetime(2026, 12, 1, 0, 0))]
    path = _write(tmp_path, xlsx_bytes(HEADER, rows), 'xlsx')

    header, parsed = parse_results_file(path, 'xlsx')
    normalized, errors, _ = _validate([parsed[0][1]], header=header)

    assert errors == []
    assert normalized[0]['values']['data_leitura'] == '2026-12-01'


def test_openpyxl_uses_defusedxml():
    assert openpyxl.xml.DEFUSEDXML is True


def test_file_without_header_is_invalid(tmp_path):
    with pytest.raises(ValidationError) as caught:
        parse_results_file(_write(tmp_path, b'\n\n'), 'csv')

    assert caught.value.code == 'invalid_results_file'


def test_broken_xlsx_is_invalid(tmp_path):
    path = _write(tmp_path, csv_bytes(HEADER, [_row()]), 'xlsx')

    with pytest.raises(ValidationError) as caught:
        parse_results_file(path, 'xlsx')

    assert caught.value.code == 'invalid_results_file'


def test_more_than_ten_thousand_rows_is_invalid(tmp_path):
    rows = [_row(experiment=str(i)) for i in range(1, MAX_RESULT_ROWS + 2)]

    with pytest.raises(ValidationError) as caught:
        parse_results_file(_write(tmp_path, csv_bytes(HEADER, rows)), 'csv')

    assert caught.value.code == 'invalid_results_file'


def test_ten_thousand_rows_are_read(tmp_path):
    rows = [_row(experiment=str(i)) for i in range(1, MAX_RESULT_ROWS + 1)]

    _, parsed = parse_results_file(
        _write(tmp_path, csv_bytes(HEADER, rows)), 'csv'
    )

    assert len(parsed) == MAX_RESULT_ROWS


# ---------------------------------------------------------------------------
# Validação (T031)
# ---------------------------------------------------------------------------


def test_valid_rows_have_no_errors():
    normalized, errors, count = _validate(_full())

    assert (errors, count) == ([], 0)
    assert normalized == [
        {
            'line': 2,
            'values': {
                'codigo_amostra': CODE,
                'experimento': 1,
                'replica': 1,
                'observacao': 'Leitura ok',
                'contagem': 7,
                'absorbancia': '0.153',
                'data_leitura': '2026-12-01',
                'aspecto': 'Límpido',
            },
        }
    ]


def test_header_out_of_order_stops_validation():
    header = [*RESERVED, 'contagem', 'observacao', *HEADER[5:]]

    normalized, errors, count = _validate(_full(), header=header)

    assert normalized == []
    assert {e['code'] for e in errors} == {'header_mismatch'}
    assert {e['column'] for e in errors} == {'observacao', 'contagem'}
    assert count == len(errors)


def test_header_missing_column():
    normalized, errors, _ = _validate(_full(), header=HEADER[:-1])

    assert normalized == []
    assert _codes(errors) == [(1, 'aspecto', 'header_mismatch')]


def test_header_extra_column():
    normalized, errors, _ = _validate(_full(), header=[*HEADER, 'sobra'])

    assert normalized == []
    assert _codes(errors) == [(1, None, 'header_mismatch')]
    assert 'sobra' not in errors[0]['message']


@pytest.mark.parametrize(
    ('column', 'value'),
    [
        ('contagem', '7,5'),
        ('absorbancia', '1.000,5'),
        ('data_leitura', '31/02/2026'),
        ('aspecto', 'Opaco'),
        ('experimento', '0'),
        ('replica', '-1'),
    ],
)
def test_invalid_value_by_type(column, value):
    rows = [_row(**{column: value})]
    if column in RESERVED:
        index = RESERVED.index(column)
        rows[0][index] = value

    _, errors, _ = _validate(rows)

    assert (2, column, 'invalid_value') in _codes(errors)
    assert value not in str(errors)


def test_required_empty_cell_is_reported():
    _, errors, _ = _validate([_row(absorbancia=' ')])

    assert _codes(errors) == [(2, 'absorbancia', 'required_missing')]


def test_optional_empty_cell_becomes_null():
    normalized, errors, _ = _validate([_row(contagem='', aspecto='')])

    assert errors == []
    assert normalized[0]['values']['contagem'] is None
    assert normalized[0]['values']['aspecto'] is None


def test_unknown_code_does_not_name_the_owner():
    _, errors, _ = _validate([*_full(), *_full(OTHER)])

    [error] = [e for e in errors if e['code'] == 'unknown_code']
    assert (error['line'], error['column']) == (3, 'codigo_amostra')
    assert OTHER not in error['message']
    assert 'Laboratório' not in error['message']


def test_duplicate_row():
    _, errors, _ = _validate([_row(), _row()])

    assert _codes(errors) == [(3, None, 'duplicate_row')]


def test_missing_code():
    _, errors, _ = _validate(_full(), codes=(CODE, OTHER))

    assert _codes(errors) == [(None, None, 'missing_code')]
    assert OTHER in errors[0]['message']


def test_below_min_experiments():
    _, errors, _ = _validate(_full(), mins=(2, 1))

    assert _codes(errors) == [(None, None, 'below_min_experiments')]


def test_below_min_replicates():
    rows = [_row(replicate='1'), _row(replicate='2')]

    _, errors, _ = _validate(rows, mins=(1, 3))

    assert _codes(errors) == [(None, None, 'below_min_replicates')]
    assert errors[0]['message'] == (
        f'O código {CODE} tem 2 réplicas no experimento 1; o mínimo é 3.'
    )


@pytest.mark.parametrize('value', ['1,5', '1.5', '1.50', '+1,5'])
def test_decimal_comma_and_point_normalize(value):
    normalized, errors, _ = _validate([_row(absorbancia=value)])

    assert errors == []
    assert normalized[0]['values']['absorbancia'] == '1.5'


@pytest.mark.parametrize(
    'value',
    [
        '0.12345678901234567890123456789',
        '12345678901234567890123456789012345.5',
        '1000000000000000000000000000001',
    ],
)
def test_decimal_keeps_every_digit_sent(value):
    normalized, errors, _ = _validate([_row(absorbancia=value)])

    assert errors == []
    assert normalized[0]['values']['absorbancia'] == value


def test_brazilian_date_becomes_iso():
    normalized, errors, _ = _validate([_row(data_leitura='01/12/2026')])

    assert errors == []
    assert normalized[0]['values']['data_leitura'] == '2026-12-01'


def test_excel_native_values_are_accepted():
    row = [CODE, 1, 1.0, 'ok', 7, 0.25, date(2026, 12, 1), 'Turvo']

    normalized, errors, _ = _validate([row])

    assert errors == []
    assert normalized[0]['values']['replica'] == 1
    assert normalized[0]['values']['absorbancia'] == '0.25'


def test_select_ignores_case_and_spaces_and_keeps_the_option():
    normalized, errors, _ = _validate([_row(aspecto='  límpido ')])

    assert errors == []
    assert normalized[0]['values']['aspecto'] == 'Límpido'


def test_code_is_trimmed_and_upper_cased():
    normalized, errors, _ = _validate([_row(code=f' {CODE.lower()} ')])

    assert errors == []
    assert normalized[0]['values']['codigo_amostra'] == CODE


def test_no_message_repeats_the_sent_value():
    rows = [
        _row(contagem=SECRET, absorbancia=SECRET),
        _row(code=SECRET, experiment='2'),
    ]
    rows[1][2] = SECRET

    _, errors, _ = _validate(rows)

    assert errors
    assert SECRET not in str(errors)


def test_more_than_500_errors_are_cut_by_line_with_the_total():
    total = MAX_PREVIEW_ERRORS + 101
    rows = [
        _row(experiment=str(i), absorbancia='x') for i in range(1, total + 1)
    ]

    _, errors, count = _validate(rows)

    assert count == total
    assert len(errors) == MAX_PREVIEW_ERRORS
    lines = [e['line'] for e in errors]
    assert lines == list(range(2, MAX_PREVIEW_ERRORS + 2))

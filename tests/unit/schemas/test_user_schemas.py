import pytest
from pydantic import ValidationError

from pivma.core.schemas.accounts import (
    ForgotPasswordRequest,
    ResetPasswordRequest,
    SelfUserUpdate,
    UserPublic,
    UserSchema,
    UserUpdate,
)

MAX_FULL_NAME_LENGTH = 255


def make_user(**overrides):
    values = {
        'username': 'valid.user',
        'email': 'Valid.User@Example.COM',
        'full_name': 'Valid User',
        'password': 'Valid-Passphrase-2026',
    }
    return UserSchema(**(values | overrides))


@pytest.mark.parametrize(
    'username',
    ['ab', 'a' * 65, 'invalid user', 'inválido', 'user/invalid'],
)
def test_user_schema_rejects_invalid_username(username):
    with pytest.raises(ValidationError):
        make_user(username=username)


@pytest.mark.parametrize('username', ['abc', 'a' * 64, 'A._-09'])
def test_user_schema_accepts_username_limits(username):
    assert make_user(username=username).username == username


def test_user_schema_trims_identifiers_and_preserves_case():
    user = make_user(
        username='  User.Name  ', email='  User.Name@Example.COM  '
    )

    assert user.username == 'User.Name'
    assert user.email == 'User.Name@Example.COM'


def test_user_schema_trims_full_name():
    assert make_user(full_name='  Maria Silva  ').full_name == 'Maria Silva'


def test_user_schema_accepts_full_name_limit():
    assert len(make_user(full_name='a' * MAX_FULL_NAME_LENGTH).full_name) == (
        MAX_FULL_NAME_LENGTH
    )


def test_user_update_trims_full_name():
    assert UserUpdate(full_name='  Maria Silva  ').full_name == 'Maria Silva'


def test_user_update_accepts_all_editable_fields_and_trims_values():
    user = UserUpdate(
        username='  new.user  ',
        email='  New.User@Example.COM  ',
        full_name='  New User  ',
        password='New-Passphrase-2026',
    )

    assert user.username == 'new.user'
    assert user.email == 'New.User@Example.COM'
    assert user.full_name == 'New User'
    assert user.password == 'New-Passphrase-2026'


def test_user_update_requires_at_least_one_field():
    with pytest.raises(ValidationError):
        UserUpdate()


@pytest.mark.parametrize(
    'field', ['username', 'email', 'full_name', 'password']
)
def test_user_update_rejects_null_fields(field):
    with pytest.raises(ValidationError):
        UserUpdate(**{field: None})


def test_user_schema_requires_full_name():
    with pytest.raises(ValidationError):
        UserSchema(
            username='valid.user',
            email='Valid.User@Example.COM',
            password='Valid-Passphrase-2026',
        )


@pytest.mark.parametrize(
    'full_name', ['', '   ', 'a' * (MAX_FULL_NAME_LENGTH + 1)]
)
def test_user_schema_rejects_invalid_full_name(full_name):
    with pytest.raises(ValidationError):
        make_user(full_name=full_name)


@pytest.mark.parametrize(
    'password',
    ['a' * 7, 'a' * 129, 'valid password', 'valid\tpassword', 'valid\npass'],
)
def test_user_schema_rejects_invalid_password(password):
    with pytest.raises(ValidationError):
        make_user(password=password)


@pytest.mark.parametrize('password', ['á' * 8, '🧪' * 128])
def test_user_schema_accepts_unicode_password_limits(password):
    assert make_user(password=password).password == password


def test_user_schema_rejects_extra_fields():
    with pytest.raises(ValidationError):
        make_user(role='admin')


def test_user_email_fields_keep_openapi_format():
    assert UserSchema.model_json_schema()['properties']['email']['format'] == (
        'email'
    )
    assert UserPublic.model_json_schema()['properties']['email']['format'] == (
        'email'
    )


def test_self_update_trims_full_name():
    assert SelfUserUpdate(full_name='  Maria Silva  ').full_name == (
        'Maria Silva'
    )


def test_self_update_requires_full_name_or_new_password():
    with pytest.raises(
        ValidationError, match='Informe o nome completo ou a nova senha.'
    ):
        SelfUserUpdate()


def test_self_update_rejects_null_full_name():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(full_name=None)

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('full_name',)
    ]


def test_self_update_rejects_blank_full_name():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(full_name='   ')

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('full_name',)
    ]


def test_self_update_rejects_too_long_full_name():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(full_name='a' * (MAX_FULL_NAME_LENGTH + 1))

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('full_name',)
    ]


def test_self_update_accepts_password_change():
    payload = SelfUserUpdate(
        current_password='atual', new_password='NovaSenha-2026'
    )

    assert payload.current_password == 'atual'
    assert payload.new_password == 'NovaSenha-2026'


def test_self_update_requires_current_password_for_new_password():
    with pytest.raises(
        ValidationError, match='Informe a senha atual para trocar a senha.'
    ):
        SelfUserUpdate(new_password='NovaSenha-2026')


def test_self_update_rejects_current_password_without_new_password():
    with pytest.raises(ValidationError, match='Informe a nova senha.'):
        SelfUserUpdate(current_password='atual')


def test_self_update_rejects_name_with_current_password_only():
    with pytest.raises(ValidationError, match='Informe a nova senha.'):
        SelfUserUpdate(full_name='Maria', current_password='atual')


def test_self_update_rejects_too_short_new_password():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(current_password='atual', new_password='a' * 7)

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('new_password',)
    ]


def test_self_update_rejects_too_long_new_password():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(current_password='atual', new_password='a' * 129)

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('new_password',)
    ]


def test_self_update_rejects_new_password_with_whitespace():
    with pytest.raises(ValidationError, match='Senha inválida.') as exc_info:
        SelfUserUpdate(
            current_password='atual', new_password='Nova Senha-2026'
        )

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('new_password',)
    ]


def test_self_update_accepts_one_character_current_password():
    payload = SelfUserUpdate(
        current_password='x', new_password='NovaSenha-2026'
    )

    assert payload.current_password == 'x'


def test_self_update_rejects_empty_current_password():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(current_password='', new_password='NovaSenha-2026')

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('current_password',)
    ]


def test_self_update_rejects_too_long_current_password():
    with pytest.raises(ValidationError) as exc_info:
        SelfUserUpdate(
            current_password='a' * 129, new_password='NovaSenha-2026'
        )

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('current_password',)
    ]


# --- Spec 039: recuperação de senha ---


def test_forgot_password_request_trims_email_and_preserves_case():
    payload = ForgotPasswordRequest(email='  Maria@Exemplo.org  ')

    assert payload.email == 'Maria@Exemplo.org'


def test_forgot_password_request_rejects_invalid_email():
    with pytest.raises(ValidationError) as exc_info:
        ForgotPasswordRequest(email='nao-e-email')

    assert [error['loc'] for error in exc_info.value.errors()] == [('email',)]


def test_forgot_password_request_rejects_extra_field():
    with pytest.raises(ValidationError) as exc_info:
        ForgotPasswordRequest(email='a@b.org', username='x')

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('username',)
    ]


def test_reset_password_request_accepts_token_and_valid_password():
    payload = ResetPasswordRequest(token='t', new_password='NovaSenha-2026')

    assert payload.token == 't'
    assert payload.new_password == 'NovaSenha-2026'


@pytest.mark.parametrize(
    'new_password',
    ['a' * 7, 'a' * 129, 'Nova Senha-2026'],
    ids=['too_short', 'too_long', 'with_space'],
)
def test_reset_password_request_rejects_invalid_new_password(new_password):
    with pytest.raises(ValidationError) as exc_info:
        ResetPasswordRequest(token='t', new_password=new_password)

    assert [error['loc'] for error in exc_info.value.errors()] == [
        ('new_password',)
    ]


@pytest.mark.parametrize('token', ['', 'a' * 129], ids=['empty', 'too_long'])
def test_reset_password_request_rejects_invalid_token(token):
    with pytest.raises(ValidationError) as exc_info:
        ResetPasswordRequest(token=token, new_password='NovaSenha-2026')

    assert [error['loc'] for error in exc_info.value.errors()] == [('token',)]


def test_reset_password_request_rejects_extra_field():
    with pytest.raises(ValidationError) as exc_info:
        ResetPasswordRequest(
            token='t', new_password='NovaSenha-2026', email='a@b.org'
        )

    assert [error['loc'] for error in exc_info.value.errors()] == [('email',)]


@pytest.mark.parametrize(
    'build',
    [
        lambda email: make_user(email=email),
        lambda email: UserUpdate(email=email),
        lambda email: ForgotPasswordRequest(email=email),
    ],
    ids=['create', 'update', 'forgot_password'],
)
def test_email_with_display_name_is_rejected(build):
    """Spec 052, R12: o nome antes do endereço faria o e-mail gravado não
    bater com o da conta."""
    with pytest.raises(ValidationError) as exc_info:
        build('Maria Silva <maria@exemplo.org>')

    assert [error['loc'] for error in exc_info.value.errors()] == [('email',)]

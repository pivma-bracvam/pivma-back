# Contrato: autorização do Grupo Gestor

Nenhuma rota nova e nenhum campo novo. Muda quem recebe sucesso, `403` ou `404`, em processos criados com a versão nova dos templates.

## Designação e convite

Rotas: `POST /processes/{id}/participants`, `DELETE /processes/{id}/participants/{assignment_id}`, `POST /processes/{id}/participants/roles/{role_key}/complete`, `POST /processes/{id}/participants/invites`, `GET /processes/{id}/participants/invites`, `POST .../participants/invites/{invite_id}/resend`, `POST .../participants/invites/{invite_id}/revoke`.

| Quem | Patrocinador, Grupo Gestor | Seis cargos da Fase 2 | `study_manager`, `peer_reviewer`, `regulatory_observer` |
|---|---|---|---|
| Admin, BraCVAM | permitido | permitido | permitido |
| Grupo Gestor | `403` | permitido | `403` |
| Grupo Gestor com conflito de interesse vigente | `403` | `403` | `403` |
| Demais cargos | `403` | `403` | `403` |

`GET .../invites` devolve ao Grupo Gestor só os convites dos seis cargos.

## Leitura de participantes e linha do tempo

| Quem | `GET /processes/{id}/participants` e `GET .../participants/history` | Eventos de designação e convite na linha do tempo |
|---|---|---|
| Admin, BraCVAM, Grupo Gestor | todos | todos |
| Demais cargos | só os próprios | só os próprios |

## Homologação

`POST /processes/{id}/structure-approval/decision`: BraCVAM e Grupo Gestor decidem. Admin recebe `403`. Os demais recebem `404`.

## Amostras

Rotas de `/processes/{id}/samples/*`: BraCVAM e Grupo de Seleção de Amostras acessam. O Admin vê a atividade, mas não a edita, e recebe `403`. Grupo Gestor e os demais recebem `404`.

## Processos da versão anterior

Nada muda: o Grupo Gestor recebe `403` nas designações e `404` na decisão da homologação, e o BraCVAM recebe `403` nas amostras.

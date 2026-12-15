# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""API REST v1 — a superfície que qualquer aplicativo consome.

Por que dentro do Odoo e não num FastAPI separado
--------------------------------------------------
A opção de um serviço FastAPI à parte foi avaliada e descartada por
quatro razões concretas:

* **Autenticação duplicada.** Token, código de 6 dígitos e resposta
  neutra contra enumeração de CPF teriam de existir dos dois lados — ou
  o FastAPI vira um proxy que não faz nada.
* **Transação partida.** Agendar valida disponibilidade, ausência, sala
  e convênio. Aqui é uma transação: falhou, desfez tudo. Via RPC de
  fora, cada chamada é sua própria transação, e dá para criar a consulta
  e falhar no log, deixando meio agendamento.
* **Custo de rede.** gz_horarios_disponiveis faz cinco buscas no ORM, e
  a grade de 14 dias multiplica isso. Dentro do Odoo é acesso direto ao
  banco; via RPC vira dezenas de idas e voltas para desenhar uma tela.
* **Mais um processo** para subir, monitorar e depurar.

Se um dia fizer sentido, o FastAPI entra como GATEWAY na frente desta
REST — cache, agregação, rate limit — sem reimplementar regra nenhuma.

Por que não a API nativa (XML-RPC) para o app
----------------------------------------------
Ela é excelente para integração servidor-a-servidor: cooperativas, BI,
contador. Para o app do paciente, dois impedimentos:

* exige res.users por paciente — mil pacientes viram mil linhas em toda
  lista de usuários e todo relatório de segurança;
* expõe o ORM inteiro. Um token vazado leria qualquer coisa que a
  permissão permitisse, em vez de ficar limitado a estas operações.

REST de verdade
---------------
type="http" com make_json_response, e não type="json": o JSON-RPC do
Odoo devolve 200 com envelope de erro para tudo, e quem escreve app
espera 401, 404, 409, 429. Sem status correto, o cliente precisa
inspecionar o corpo para saber se deu certo — e trata erro como
sucesso na primeira distração.

Versionamento
-------------
/api/v1/ desde o começo. Renomear agora é gratuito; depois de publicado
numa loja de aplicativos, cada mudança de formato quebra quem não
atualizou. A v1 permanece enquanto houver app usando.

Canal, confirmação, remarcação e fuso (upgrade clínico, tarefa A2)
-----------------------------------------------------------------
* Toda consulta que o app cria — a marcação e a que nasce da remarcação
  de uma falta — sai com o canal "app" (`gz_consultas_app`, contexto
  `gz_canal`). Antes saía "portal": o usuário público é share.
* O pedido de cancelamento é uma CONFIRMAÇÃO "avisou que não vem" pelo
  canal "app" (`gz_marcar_confirmacao`), não uma escrita direta no campo.
* Reagendar devolve a consulta AGENDADA: na falta ou cancelada, a NOVA
  (outro `id`), que é o retorno de `gz_remarcar`.
* `data_local` sai no fuso da filial da consulta (`_gz_local`), nunca no
  do usuário público.
* A empresa da consulta é a do profissional, informada no `create`.
"""
import functools
import json
import logging

from markupsafe import Markup

from odoo import _, fields, http

from ..models.paciente_acesso import _gz_hash_token
from odoo.exceptions import (
    AccessDenied, ConcurrencyError, UserError, ValidationError)
from odoo.http import request

_logger = logging.getLogger(__name__)

LIMITE_HISTORICO = 50

# Teto de solicitações de código por telefone, por hora. Sem ele,
# /acesso/solicitar permite disparar WhatsApp em massa contra números de
# terceiros — com custo real para a clínica e o número entrando em rota
# de bloqueio na Meta.
LIMITE_CODIGO_HORA = 5

# Canal do aplicativo: o mesmo código em `gz_canal` (CANAIS) e em
# `gz_confirmada_canal` (CONFIRMACAO_CANAL), `models/gz_selecoes.py`.
CANAL_APP = "app"


# ----------------------------------------------------------------------
# Infraestrutura
# ----------------------------------------------------------------------
def _json(dados, status=200):
    return request.make_json_response(dados, status=status)


def gz_consultas_app():
    """`gz.clinica.consulta` como o aplicativo a usa: `sudo()` (as rotas
    são auth="public") e o canal "app" no CONTEXTO.

    No contexto, e não no `vals` da marcação: a consulta nova que nasce da
    remarcação de uma falta (`gz_remarcar`) e o canal deduzido de um
    cancelamento (`_default_gz_canal`) leem dali. Sem ele, o padrão do
    campo via o usuário público (share) e gravava "portal".

    Compartilhado com a jsonrpc (`app_api.py`): as duas superfícies do app
    criam pelo mesmo caminho.
    """
    return request.env["gz.clinica.consulta"].sudo().with_context(
        gz_canal=CANAL_APP)


def gz_profissional_agendavel(valor):
    """Profissional de saúde (ativo) que o app pode agendar, ou vazio.

    Só quem `/profissionais` lista: o agendamento aceitava qualquer
    funcionário pelo id. E é dele a empresa da consulta — informada no
    `create`, nunca a do usuário público (o padrão do campo).
    """
    Funcionario = request.env["hr.employee"].sudo()
    try:
        profissional_id = int(valor)
    except (TypeError, ValueError):
        return Funcionario.browse()
    return Funcionario.search([("id", "=", profissional_id),
                               ("is_profissional_saude", "=", True)],
                              limit=1)


class _GzRespostaMemorizada(Exception):
    """A operação perdeu a corrida da idempotência: outra requisição com a
    mesma chave terminou antes. Levantada DENTRO do savepoint da operação
    (que é desfeita) e trazendo a resposta memorizada pela vencedora."""

    def __init__(self, resposta, status):
        super().__init__(status)
        self.resposta = resposta
        self.status = status


class _GzChaveReutilizada(Exception):
    """Na corrida, a chave apareceu gravada por OUTRO endpoint."""


def _chave_reutilizada():
    return _erro(_("Esta chave de idempotência já foi usada em outra "
                   "operação."), "chave_reutilizada", 422)


def _memorizar(Idem, chave, paciente, caminho, resposta):
    """Grava a resposta sob a chave — no MESMO savepoint da operação.

    A chave e a operação são uma coisa só. Gravadas em separado, duas
    requisições com a mesma chave (o app repetindo enquanto a primeira
    ainda corre) passavam as duas pela busca da entrada, executavam as
    duas e a segunda só perdia no UNIQUE da chave — depois de ter criado
    a SEGUNDA consulta, que ficava gravada (o `gz_gravar` devolve False e
    ninguém olhava).

    Aqui, `gz_gravar` False quer dizer que a outra terminou antes:

    * a chave dela aparece → levanta `_GzRespostaMemorizada` (a operação
      desta é desfeita e a resposta é a da primeira);
    * aparece de OUTRO endpoint → `_GzChaveReutilizada` (422, desfeita);
    * não aparece: a transação é REPEATABLE READ e o retrato dela é
      anterior ao commit da outra. `ConcurrencyError` faz o Odoo desfazer
      e repetir a requisição inteira (`odoo/service/model.py`, `retrying`);
      na repetição, a busca da entrada encontra a chave.
    """
    status = resposta.status_code
    if status >= 400:
        return
    try:
        corpo = json.loads(resposta.get_data() or b"{}")
    except ValueError:
        return          # resposta não-JSON: nada a memorizar
    if Idem.gz_gravar(chave, paciente, caminho, corpo, status):
        return
    anterior = Idem.gz_buscar(chave, paciente, caminho)
    if anterior and anterior.get("conflito"):
        raise _GzChaveReutilizada()
    if anterior:
        raise _GzRespostaMemorizada(anterior["resposta"], anterior["status"])
    raise ConcurrencyError(
        "API v1: chave de idempotência gravada por requisição concorrente "
        "e ainda invisível nesta transação; repetindo.")


def _erro(mensagem, codigo, status):
    """Erro com status HTTP real.

    O corpo traz um `codigo` estável — o app decide o que fazer por ele,
    não pelo texto, que muda com tradução e revisão.
    """
    return _json({"erro": codigo, "mensagem": mensagem}, status=status)


def autenticado(func):
    """Resolve o token e injeta o paciente.

    Decorador e não repetição em cada endpoint: nove verificações
    iguais copiadas viram oito, na primeira vez que alguém acrescenta
    uma rota e esquece a linha.
    """
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        # Token SÓ pelo header.
        #
        # A primeira versão aceitava ?token=... como alternativa. Query
        # string vaza para log de acesso do servidor, histórico do
        # navegador, cabeçalho Referer e log de proxy — um token de 180
        # dias circulando por esses quatro lugares é o mesmo que
        # publicá-lo.
        token = (request.httprequest.headers.get("Authorization", "")
                 .removeprefix("Bearer ").strip())
        Acesso = request.env["gz.clinica.paciente.acesso"].sudo()
        paciente = Acesso.gz_paciente_do_token(token)
        if not paciente:
            return _erro(_("Sessão expirada. Entre novamente."),
                         "token_invalido", 401)
        sessao = Acesso.gz_sessao_do_token(token)
        kwargs["paciente"] = paciente

        caminho = request.httprequest.path
        metodo = request.httprequest.method
        Auditoria = request.env["gz.clinica.api.auditoria"]

        # ── Idempotência ─────────────────────────────────────────────
        #
        # O paciente toca "Agendar", a rede oscila, o app não recebe
        # resposta e tenta de novo: duas consultas para o mesmo horário.
        # Com a chave, a segunda tentativa recebe a MESMA resposta da
        # primeira, sem criar nada.
        #
        # Só em escrita: GET repetido não causa dano, e guardar a
        # resposta dele encheria a tabela sem propósito.
        chave = request.httprequest.headers.get("Idempotency-Key", "").strip()
        Idem = request.env["gz.clinica.api.idempotencia"]
        memorizar = bool(chave) and metodo in ("POST", "PUT", "DELETE")
        if memorizar:
            anterior = Idem.gz_buscar(chave, paciente, caminho)
            if anterior and anterior.get("conflito"):
                return _chave_reutilizada()
            if anterior:
                Auditoria.gz_registrar(paciente, sessao, caminho, metodo,
                                       anterior["status"], "idempotente")
                return _json(anterior["resposta"], status=anterior["status"])

        # SAVEPOINT em volta do endpoint inteiro.
        #
        # Sem ele, capturar a exceção e responder 409 mantém a escrita
        # parcial: o Odoo commita a transação ao devolver a resposta,
        # porque do ponto de vista dele nada falhou — nós engolimos o
        # erro. Agendar cria a consulta, falha na validação seguinte, e
        # a consulta fica no banco com o app tendo recebido "horário
        # indisponível".
        #
        # É o MESMO defeito que corrigimos treze vezes nos crons desta
        # base, e eu o reintroduzi aqui na primeira versão. O padrão se
        # repete sempre que se captura exceção sem desfazer o que veio
        # antes.
        #
        # A chave de idempotência é gravada DENTRO deste savepoint
        # (`_memorizar`, upgrade clínico A2): perdida a corrida, a
        # operação é desfeita junto.
        try:
            with request.env.cr.savepoint():
                resposta = func(self, *args, **kwargs)
                if memorizar:
                    _memorizar(Idem, chave, paciente, caminho, resposta)
        except _GzRespostaMemorizada as memorizada:
            Auditoria.gz_registrar(paciente, sessao, caminho, metodo,
                                   memorizada.status, "idempotente")
            return _json(memorizada.resposta, status=memorizada.status)
        except _GzChaveReutilizada:
            Auditoria.gz_registrar(paciente, sessao, caminho, metodo, 422)
            return _chave_reutilizada()
        except ConcurrencyError:
            raise           # o `retrying` do Odoo desfaz e repete
        except (UserError, ValidationError) as exc:
            # Mensagem do Odoo é escrita para a recepção e cita regra
            # interna. Logamos inteira e devolvemos o essencial.
            _logger.info("API v1: regra de negócio recusou — %s", exc)
            Auditoria.gz_registrar(paciente, sessao, caminho, metodo, 409)
            return _erro(str(exc), "regra_negocio", 409)
        except Exception:  # noqa: BLE001
            _logger.exception("API v1: erro inesperado em %s", func.__name__)
            Auditoria.gz_registrar(paciente, sessao, caminho, metodo, 500)
            return _erro(_("Erro interno. Tente novamente."),
                         "erro_interno", 500)

        # ── Auditoria ────────────────────────────────────────────────
        #
        # A LGPD trata dado de saúde como sensível e exige registro de
        # quem acessou o quê. Sem isto, um token vazado não deixa
        # rastro — e a clínica não consegue responder o que foi lido.
        #
        # Gravado DEPOIS da resposta e com status real: erro também é
        # acesso, e tentativa recusada é justamente o que interessa
        # numa investigação.
        Auditoria.gz_registrar(paciente, sessao, caminho, metodo,
                               resposta.status_code)
        return resposta
    return wrapper


def _corpo():
    """Lê o JSON do corpo. REST manda dados no body, não em query.

    Nunca levanta: corpo malformado devolve dicionário vazio, e o
    endpoint recusa por parâmetro faltando (400 em JSON). Se
    propagasse, o HttpDispatcher do Odoo devolveria uma PÁGINA HTML de
    erro — e o app receberia HTML onde espera JSON, quebrando o parser
    do cliente com uma mensagem que não ajuda ninguém.
    """
    try:
        return json.loads(request.httprequest.get_data() or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}


def _rota_publica(func):
    """Blinda endpoint sem autenticação.

    Os endpoints autenticados são protegidos pelo decorador
    @autenticado, que captura tudo. Os públicos — índice, openapi,
    solicitar, validar — não tinham nada: uma exceção ali escapa para o
    HttpDispatcher, que responde com página HTML.

    Descoberto lendo http.py do Odoo 19: handle_error devolve
    InternalServerError() para exceção não prevista, e isso é HTML.
    """
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            with request.env.cr.savepoint():
                return func(self, *args, **kwargs)
        except (AccessDenied,):
            raise                      # tratado pelo próprio endpoint
        except (UserError, ValidationError) as exc:
            return _erro(str(exc), "regra_negocio", 409)
        except Exception:  # noqa: BLE001
            _logger.exception("API v1: erro em rota pública %s",
                              func.__name__)
            return _erro(_("Erro interno. Tente novamente."),
                         "erro_interno", 500)
    return wrapper


# ----------------------------------------------------------------------
# Serializadores
# ----------------------------------------------------------------------
def _consulta_json(c):
    # Fuso da FILIAL da consulta (`_gz_local`), não o do usuário: aqui o
    # usuário é o público, e `context_timestamp` usava o fuso dele.
    local = c._gz_local(c.data_hora)
    return {
        "id": c.id,
        "referencia": c.name,
        "data": fields.Datetime.to_string(c.data_hora),
        "data_local": local.strftime("%d/%m/%Y %H:%M") if local else "",
        "profissional": {
            "id": c.profissional_id.id or None,
            "nome": c.profissional_id.name or "",
        },
        "consultorio": c.consultorio_id.name or "",
        "estado": c.estado,
        "estado_rotulo": dict(c._fields["estado"].selection).get(c.estado, ""),
        "confirmada": c.gz_confirmada or None,
        "avaliada": bool(c.gz_nps_em),
        "pode_cancelar": c.estado == "agendada",
        "pode_reagendar": c.estado in ("agendada", "cancelada", "falta"),
        "pode_avaliar": c.estado == "finalizada" and not c.gz_nps_em,
    }


def _profissional_json(p):
    return {
        "id": p.id,
        "nome": p.name,
        "especialidade": p.especialidade_id.name or "",
        "tipo": p.tipo_profissional or "",
    }


class GzClinicaApiV1(http.Controller):

    # ------------------------------------------------------------------
    # Descoberta
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica", type="http", auth="public",
                methods=["GET"], csrf=False)
    @_rota_publica
    def indice(self, **kw):
        """Índice da API. Aponta para a especificação.

        Existe porque desenvolvedor de app abre a URL raiz primeiro. Sem
        isto ele recebe 404 e conclui que o servidor está errado.
        """
        return _json({
            "nome": "GZ Clínica API",
            "versao": "v1",
            "openapi": "/api/v1/clinica/openapi.json",
            "autenticacao": "Bearer token no header Authorization",
        })

    @http.route("/api/v1/clinica/openapi.json", type="http", auth="public",
                methods=["GET"], csrf=False)
    @_rota_publica
    def openapi(self, **kw):
        """Especificação OpenAPI 3.

        Serve para o desenvolvedor do app importar no Postman ou gerar o
        cliente automaticamente. Escrita à mão e não gerada por
        introspecção: gerador tira nome de campo do modelo, e o contrato
        da API precisa poder divergir do banco — é o que permite mudar o
        modelo sem quebrar quem consome.
        """
        return _json(_ESPEC_OPENAPI)

    @http.route("/api/v1/clinica/<path:qualquer>", type="http",
                auth="public", methods=["GET", "POST", "PUT", "DELETE"],
                csrf=False)
    @_rota_publica
    def nao_encontrado(self, qualquer=None, **kw):
        """Captura rota inexistente sob /api/v1/ e devolve JSON.

        Sem isto o Odoo entrega a PÁGINA HTML de 404 — e o app que
        errou o caminho, ou que ficou desatualizado depois de uma
        mudança, recebe HTML no lugar de JSON e quebra no parser, com
        uma mensagem que não diz o que aconteceu.

        Werkzeug prioriza a regra mais específica, então esta só entra
        quando nenhuma outra casou. É o comportamento desejado de um
        catch-all: existir sem atrapalhar.
        """
        return _erro(
            _("Endpoint não encontrado. Veja /api/v1/clinica/openapi.json"),
            "rota_inexistente", 404)

    # ------------------------------------------------------------------
    # Autenticação
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica/acesso/solicitar", type="http",
                auth="public", methods=["POST"], csrf=False)
    @_rota_publica
    def acesso_solicitar(self, **kw):
        """Etapa 1 — envia código ao telefone cadastrado.

        Resposta IDÊNTICA em sucesso e falha. Diferenciar transformaria
        isto num verificador de cadastro: quem quisesse saber se alguém
        é paciente da clínica descobriria testando CPFs — e isso é dado
        de saúde.
        """
        dados = _corpo()
        neutra = {
            "mensagem": _("Se os dados conferirem, você receberá um código "
                          "no telefone cadastrado."),
        }
        if not self._dentro_do_limite(dados.get("cpf")):
            return _erro(_("Muitas tentativas. Aguarde alguns minutos."),
                         "limite_excedido", 429)
        try:
            request.env["gz.clinica.paciente.acesso"].sudo(
            ).gz_solicitar_codigo(dados.get("cpf"),
                                  dados.get("data_nascimento"))
        except Exception:  # noqa: BLE001
            _logger.warning("API v1: falha ao solicitar acesso.",
                            exc_info=True)
        return _json(neutra, status=202)

    def _dentro_do_limite(self, cpf):
        """Rate limit por CPF, contado no BANCO.

        A primeira versão usava um dicionário em request.env.registry.
        Três defeitos, todos silenciosos:

        1. **Registry é por processo.** O Odoo roda com vários workers;
           cada um teria o seu contador, e o limite de 5 viraria 5×N na
           prática — justamente no cenário de produção.
        2. **Vazamento de memória.** O dicionário crescia sem limite,
           uma chave por CPF tentado, para sempre.
        3. **Sumia no upgrade.** Reiniciar o registry zerava tudo, e
           quem estava sendo barrado voltava a passar.

        Agora a contagem é um campo do próprio registro de acesso, que
        vale para o servidor inteiro e sobrevive a reinício.
        """
        Acesso = request.env["gz.clinica.paciente.acesso"].sudo()
        # Delega ao modelo: a rota jsonrpc do `app_api` precisa do MESMO
        # teto, e duas cópias divergem na primeira alteração. A limpeza
        # dos dígitos passou para lá junto.
        return Acesso.gz_dentro_do_limite(cpf, LIMITE_CODIGO_HORA)

    @http.route("/api/v1/clinica/acesso/validar", type="http",
                auth="public", methods=["POST"], csrf=False)
    @_rota_publica
    def acesso_validar(self, **kw):
        """Etapa 2 — troca o código pelo token."""
        dados = _corpo()
        try:
            resultado = request.env["gz.clinica.paciente.acesso"].sudo(
            ).gz_validar_codigo(dados.get("cpf"),
                                dados.get("data_nascimento"),
                                dados.get("codigo"),
                                dispositivo=dados.get("dispositivo"),
                                plataforma=dados.get("plataforma"))
            return _json(resultado)
        except AccessDenied:
            return _erro(_("Código inválido."), "codigo_invalido", 401)
        except UserError as exc:
            return _erro(str(exc), "codigo_expirado", 410)

    # ------------------------------------------------------------------
    # Perfil
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica/perfil", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def perfil(self, paciente=None, **kw):
        """Dados do paciente e situação do convênio.

        Toda tela inicial de app começa por aqui — e a situação do
        convênio é o que evita o paciente descobrir na recepção que a
        carteirinha venceu.
        """
        carteirinhas = paciente.convenio_ids.filtered("ativo")
        return _json({
            "id": paciente.id,
            "nome": paciente.name,
            "email": paciente.email or "",
            "telefone": paciente.phone or "",
            "convenios": [{
                "id": c.id,
                "nome": c.convenio_id.name,
                "identificacao": c.numero_identificacao,
                "situacao": c.gz_situacao,
                "validade": fields.Date.to_string(c.data_validade),
            } for c in carteirinhas],
        })

    @http.route("/api/v1/clinica/sessoes", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def sessoes(self, paciente=None, **kw):
        """Dispositivos com acesso ativo.

        É o "sessões ativas" que todo app de banco tem — e a única forma
        de o paciente descobrir um acesso que ele não abriu.
        """
        atual = request.httprequest.headers.get(
            "Authorization", "").removeprefix("Bearer ").strip()
        sessoes = request.env["gz.clinica.paciente.sessao"].sudo().search([
            ("paciente_id", "=", paciente.id), ("ativo", "=", True),
        ])
        return _json({"sessoes": [{
            "id": s.id,
            "dispositivo": s.dispositivo or "",
            "plataforma": s.plataforma,
            "ultimo_acesso": fields.Datetime.to_string(s.ultimo_acesso),
            # `s.token` agora e o HASH — o header traz o claro, entao
            # a comparacao passa pelo mesmo hash da criacao.
            "atual": s.token == _gz_hash_token(atual),
        } for s in sessoes]})

    @http.route("/api/v1/clinica/sessoes/<int:sessao_id>", type="http",
                auth="public", methods=["DELETE"], csrf=False)
    @autenticado
    def encerrar_sessao(self, sessao_id, paciente=None, **kw):
        """Encerra UMA sessão.

        Uma de cada vez: revogar tudo por causa de um aparelho perdido
        obrigaria o paciente a refazer o acesso em todos os outros —
        atrito no momento em que ele já está preocupado.
        """
        sessao = request.env["gz.clinica.paciente.sessao"].sudo().browse(
            int(sessao_id)).exists()
        if not sessao or sessao.paciente_id != paciente:
            return _erro(_("Sessão não encontrada."), "nao_encontrada", 404)
        sessao.action_gz_encerrar()
        return _json({"mensagem": _("Sessão encerrada.")})

    # ------------------------------------------------------------------
    # Agenda
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica/profissionais", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def profissionais(self, paciente=None, **kw):
        equipe = request.env["hr.employee"].sudo().search(
            [("is_profissional_saude", "=", True)])
        return _json({"profissionais": [_profissional_json(p) for p in equipe]})

    @http.route("/api/v1/clinica/horarios", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def horarios(self, paciente=None, profissional_id=None, dias=14, **kw):
        """Grade de vagas — o coração da tela de agendamento.

        Usa o mesmo motor das validações de salvamento. Se divergisse, o
        paciente escolheria um horário para receber erro em seguida.
        """
        if not profissional_id:
            return _erro(_("Informe o profissional."),
                         "parametro_obrigatorio", 400)
        dias_livres = request.env["gz.clinica.consulta"].sudo(
        ).gz_proximos_horarios(int(profissional_id), dias=int(dias),
                               limite=40)
        return _json({"dias": dias_livres})

    @http.route("/api/v1/clinica/consultas", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def consultas(self, paciente=None, futuras="1", **kw):
        dominio = [("paciente_id", "=", paciente.id)]
        if futuras in ("1", "true", "True"):
            dominio += [("data_hora", ">=", fields.Datetime.now()),
                        ("estado", "not in", ("cancelada", "falta"))]
            ordem = "data_hora asc"
        else:
            ordem = "data_hora desc"
        # Paginação: sem ela o app não consegue mostrar histórico além
        # das 50 primeiras, e um paciente antigo tem centenas de
        # consultas. offset/limit e não cursor porque a ordenação é
        # estável (data_hora) — cursor resolveria um problema que não
        # temos e complicaria o cliente.
        Consulta = request.env["gz.clinica.consulta"].sudo()
        limite = min(int(kw.get("limite") or LIMITE_HISTORICO), 100)
        offset = max(int(kw.get("offset") or 0), 0)
        total = Consulta.search_count(dominio)
        consultas = self._apenas_do_paciente(
            Consulta.search(dominio, order=ordem,
                            limit=limite, offset=offset), paciente)
        return _json({
            "consultas": [_consulta_json(c) for c in consultas],
            "paginacao": {"total": total, "offset": offset,
                          "limite": limite,
                          "tem_mais": offset + len(consultas) < total},
        })

    @http.route("/api/v1/clinica/consultas", type="http", auth="public",
                methods=["POST"], csrf=False)
    @autenticado
    def agendar(self, paciente=None, **kw):
        """Cria a consulta.

        Passa pelas MESMAS constraints do agendamento pela recepção:
        disponibilidade, ausência, conflito de sala. O app não tem
        caminho privilegiado — tem os mesmos limites.
        """
        dados = _corpo()
        if not (dados.get("profissional_id") and dados.get("data_hora")):
            return _erro(_("Informe profissional e horário."),
                         "parametro_obrigatorio", 400)
        profissional = gz_profissional_agendavel(dados["profissional_id"])
        if not profissional:
            return _erro(_("Profissional não encontrado."),
                         "nao_encontrada", 404)

        vals = {
            "paciente_id": paciente.id,
            "profissional_id": profissional.id,
            "company_id": profissional.company_id.id,
            "data_hora": dados["data_hora"],
            "estado": "agendada",
        }
        # tipo_consulta_id é required=True no modelo. Sem padrão, um app
        # que não o envie cria consulta que falha na constraint do banco
        # — e o paciente recebe "erro interno" por um campo que ele nem
        # deveria conhecer.
        #
        # O app PODE mandar; se não mandar, quem escolhe é o modelo: o
        # serviço padrão do PROFISSIONAL (`_gz_servico_padrao`), o mesmo
        # cuja duração a grade usou. Exigir do cliente um id de tabela
        # interna é vazar modelo de dados para a interface.
        if dados.get("tipo_consulta_id"):
            vals["tipo_consulta_id"] = int(dados["tipo_consulta_id"])
        elif not request.env["gz.clinica.tipo.consulta"].sudo().search_count(
                [], limit=1):
            # O modelo tem default agora, mas ele devolve vazio se a
            # clínica não cadastrou nenhum tipo. 503 é mais honesto que
            # deixar estourar a constraint: o problema é configuração do
            # servidor, não do pedido.
            return _erro(
                _("A clínica ainda não configurou os tipos de consulta."),
                "configuracao_ausente", 503)
        # Savepoint próprio: a constraint recusa DEPOIS do INSERT. Sem
        # ele, o `except` devolvia 409, o savepoint do portão era liberado
        # e a consulta recusada ficava gravada sem o paciente saber.
        try:
            with request.env.cr.savepoint():
                consulta = gz_consultas_app().create(vals)
        except (UserError, ValidationError):
            # 409 e não 400: o pedido estava bem formado, o horário é
            # que deixou de existir entre a consulta à grade e o envio.
            return _erro(
                _("Este horário não está mais disponível. Escolha outro."),
                "horario_indisponivel", 409)
        consulta.message_post(body=_("📱 Agendado pelo paciente no aplicativo."))
        return _json({"consulta": _consulta_json(consulta)}, status=201)

    @http.route("/api/v1/clinica/consultas/<int:consulta_id>/reagendar",
                type="http", auth="public", methods=["POST"], csrf=False)
    @autenticado
    def reagendar(self, consulta_id, paciente=None, **kw):
        """Reagenda — a segunda função mais usada, depois de agendar.

        Delega a gz_remarcar, o mesmo método do wizard da recepção:
        estados permitidos, contador de remarcações, motivo estruturado
        e chatter saem iguais nos dois caminhos.

        Responde a consulta AGENDADA, que é o retorno de `gz_remarcar`: a
        própria (agendada) ou a NOVA, com outro `id`, quando a origem é
        falta ou cancelada — a original fica no histórico (D15). Antes a
        resposta trazia a origem, e o app mostrava a falta como remarcada.
        """
        dados = _corpo()
        consulta = self._consulta_do_paciente(consulta_id, paciente)
        if not consulta:
            return _erro(_("Consulta não encontrada."), "nao_encontrada", 404)
        if not dados.get("data_hora"):
            return _erro(_("Informe o novo horário."),
                         "parametro_obrigatorio", 400)
        agendada = consulta.gz_remarcar(
            dados["data_hora"], motivo_tipo="paciente",
            observacao=dados.get("motivo") or _("Reagendado pelo aplicativo"))
        return _json({"consulta": _consulta_json(agendada)})

    @http.route("/api/v1/clinica/consultas/<int:consulta_id>/cancelar",
                type="http", auth="public", methods=["POST"], csrf=False)
    @autenticado
    def cancelar(self, consulta_id, paciente=None, **kw):
        """Registra o PEDIDO de cancelamento — não cancela.

        A vaga que abre precisa ser reoferecida, e isso é trabalho de
        recepção. Cancelamento silencioso deixaria o horário vago sem
        ninguém saber.
        """
        dados = _corpo()
        consulta = self._consulta_do_paciente(consulta_id, paciente)
        if not consulta:
            return _erro(_("Consulta não encontrada."), "nao_encontrada", 404)
        if consulta.estado != "agendada":
            return _erro(_("Esta consulta não pode mais ser cancelada pelo "
                           "aplicativo. Ligue para a clínica."),
                         "estado_invalido", 409)

        # O pedido É a resposta "avisou que não vem" à confirmação, pelo
        # canal do app — o método único grava situação, canal e hora
        # (antes, `gz_confirmada` direto e sem canal).
        consulta.gz_marcar_confirmacao("desmarcou", CANAL_APP)
        # `Markup(...) % x` escapa o argumento e preserva a tag
        # nossa (09/09/2026). Mensagem quebrada no chatter NÃO dá
        # erro: some, e o registro fica sem o resumo.
        consulta.message_post(body=Markup(_(
            "📱 <b>Paciente pediu cancelamento pelo aplicativo.</b><br/>"
            "Motivo: %s<br/>A vaga pode ser reoferecida."))
            % (dados.get("motivo") or _("não informado")))
        consulta.activity_schedule(
            "mail.mail_activity_data_todo",
            summary=_("Cancelamento pedido pelo app"),
            note=_("%s pediu para cancelar. Confirme e reofereça a vaga.")
            % paciente.name,
            user_id=consulta.profissional_id.user_id.id or request.env.uid)
        return _json({"mensagem": _("Pedido registrado. A clínica vai "
                                    "confirmar.")}, status=202)

    @http.route("/api/v1/clinica/retornos", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def retornos(self, paciente=None, **kw):
        """Retornos indicados pelo médico e ainda não agendados.

        Faltava no app: o médico marca "volta em 30 dias", a régua avisa
        uma vez por WhatsApp, e depois a informação some. Aqui ela fica
        visível o tempo todo.
        """
        pendentes = request.env["gz.clinica.consulta"].sudo().search([
            ("paciente_id", "=", paciente.id),
            ("gz_retorno_pendente", "=", True),
        ], order="gz_retorno_previsto asc")
        pendentes = self._apenas_do_paciente(pendentes, paciente)
        return _json({"retornos": [{
            "consulta_id": c.id,
            "previsto_para": fields.Date.to_string(c.gz_retorno_previsto),
            "motivo": c.gz_retorno_motivo or "",
            "profissional": _profissional_json(c.profissional_id)
            if c.profissional_id else None,
        } for c in pendentes]})

    # ------------------------------------------------------------------
    # Documentos
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica/cobrancas", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def cobrancas(self, paciente=None, **kw):
        """O que o associado pagou e o que deve — dele e dos dependentes.

        **Por que o titular vê a dos dependentes.** A fatura sai no nome
        dele: uma lista que mostrasse só as próprias esconderia
        justamente o que ele precisa pagar.

        **`valor_beneficio` vai junto de propósito.** É o número que
        mostra ao associado quanto o convênio absorveu — sem ele o
        aplicativo mostra "R$ 35" e o programa parece uma cobrança em
        vez de um benefício.

        A guarda é `_apenas_do_paciente` sobre os ATENDIMENTOS; as
        faturas vêm por `faturar_para_id`, que é o titular do token.
        """
        env = request.env
        familia = [paciente.id] + paciente.gz_dependente_ids.ids

        faturas = env["account.move"].sudo().search([
            ("partner_id", "in", familia),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
        ], order="invoice_date desc", limit=LIMITE_HISTORICO)

        consultas = env["gz.clinica.consulta"].sudo().search([
            ("paciente_id", "in", familia),
            ("procedimento_ids", "!=", False),
        ], order="data_hora desc", limit=LIMITE_HISTORICO)
        consultas = self._apenas_do_paciente(consultas, paciente)

        return _json({
            "faturas": [{
                "id": f.id,
                "numero": f.name,
                "data": str(f.invoice_date) if f.invoice_date else None,
                "vencimento": (str(f.invoice_date_due)
                               if f.invoice_date_due else None),
                "total": f.amount_total,
                "em_aberto": f.amount_residual,
                "situacao": f.payment_state,
                "de": f.partner_id.name,
            } for f in faturas],
            "atendimentos": [{
                "id": c.id,
                "data": str(c.data_hora) if c.data_hora else None,
                "paciente": c.paciente_id.name,
                "total": c.valor_total,
                "beneficio": c.valor_beneficio_total,
                "faturado": bool(c.fatura_id),
                "procedimentos": [{
                    "procedimento": p.procedimento_id.name,
                    "quantidade": p.quantidade,
                    "valor_particular": p.valor_particular,
                    "valor_associado": p.valor_associado,
                    "valor_beneficio": p.valor_beneficio,
                    "tipo": p.tipo_valor,
                } for p in c.procedimento_ids],
            } for c in consultas],
        })

    @http.route("/api/v1/clinica/precos", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def precos(self, paciente=None, procedimento_id=None, **kw):
        """Quanto ESTE paciente paga por cada procedimento.

        **O endpoint que o aplicativo consulta ANTES de agendar.** Valor
        que só aparece na recepção é o que gera discussão no balcão — e
        a segunda ligação, irritada.

        Chama `gz_preco_para`, a MESMA função do backend e do portal.
        Três implementações do cálculo divergiriam, e a divergência
        apareceria como o app prometendo um valor e a recepção cobrando
        outro.

        Sem `procedimento_id`, devolve a tabela inteira dos procedimentos
        agendáveis — é o que o app mostra na lista de serviços.
        """
        env = request.env
        Copart = env["gz.clinica.convenio.coparticipacao"].sudo()
        Proc = env["gz.clinica.procedimento"].sudo()

        if procedimento_id:
            try:
                procedimentos = Proc.browse(int(procedimento_id)).exists()
            except (TypeError, ValueError):
                # `_erro(mensagem, codigo, status)` — conferida a
                # assinatura antes de chamar; a ordem não é a óbvia.
                return _erro("Procedimento não encontrado.",
                             "procedimento_invalido", 400)
        else:
            procedimentos = Proc.search(
                [("active", "=", True)], limit=LIMITE_HISTORICO)

        if not procedimentos:
            return _erro("Procedimento não encontrado.",
                         "procedimento_invalido", 404)

        return _json({
            "paciente": paciente.name,
            "precos": [Copart.gz_preco_para(paciente, p)
                       for p in procedimentos],
        })

    @http.route("/api/v1/clinica/documentos", type="http", auth="public",
                methods=["GET"], csrf=False)
    @autenticado
    def documentos(self, paciente=None, **kw):
        """Receitas, atestados e requisições de exame.

        O que foi escrito PARA o paciente. Diagnóstico, evolução e
        anamnese ficam fora por decisão de produto: são registros de
        profissional para profissional, e lê-los sem contexto assusta
        mais que informa.
        """
        env = request.env
        prescricoes = env["gz.clinica.prescricao"].sudo().search(
            [("paciente_id", "=", paciente.id)],
            order="data desc", limit=LIMITE_HISTORICO)
        prescricoes = self._apenas_do_paciente(prescricoes, paciente)
        atestados = env["gz.clinica.atestado"].sudo().search(
            [("paciente_id", "=", paciente.id)],
            order="data_emissao desc", limit=LIMITE_HISTORICO)
        atestados = self._apenas_do_paciente(atestados, paciente)
        exames = env["gz.clinica.exame"].sudo().search(
            [("paciente_id", "=", paciente.id)],
            order="id desc", limit=LIMITE_HISTORICO)
        exames = self._apenas_do_paciente(exames, paciente)

        return _json({
            "receitas": [{
                "id": p.id,
                "referencia": p.name,
                "data": fields.Date.to_string(
                    p.data.date() if p.data else False),
                "profissional": p.profissional_id.name or "",
                "itens": [{
                    "medicamento": i.medicamento,
                    "dosagem": i.dosagem or "",
                    "via": i.via_administracao or "",
                    "posologia": i.posologia or "",
                    "duracao_dias": i.duracao_dias or 0,
                } for i in p.item_ids],
            } for p in prescricoes],
            "atestados": [{
                "id": a.id,
                "referencia": a.name,
                "data": fields.Date.to_string(a.data_emissao),
                "dias": a.dias_afastamento,
                "profissional": a.profissional_id.name or "",
            } for a in atestados],
            "exames": [{
                "id": e.id,
                "referencia": e.name,
                "tipo": e.tipo_exame or "",
                "profissional": e.profissional_id.name or "",
            } for e in exames],
        })

    # ------------------------------------------------------------------
    # Avaliação
    # ------------------------------------------------------------------
    @http.route("/api/v1/clinica/consultas/<int:consulta_id>/avaliar",
                type="http", auth="public", methods=["POST"], csrf=False)
    @autenticado
    def avaliar(self, consulta_id, paciente=None, **kw):
        dados = _corpo()
        consulta = self._consulta_do_paciente(consulta_id, paciente)
        if not consulta:
            return _erro(_("Consulta não encontrada."), "nao_encontrada", 404)
        if consulta.estado != "finalizada":
            return _erro(_("Só é possível avaliar atendimento concluído."),
                         "estado_invalido", 409)
        if not consulta.gz_registrar_avaliacao(dados.get("nota"),
                                               dados.get("comentario", "")):
            return _erro(_("A nota vai de 0 a 10."), "nota_invalida", 400)
        return _json({"mensagem": _("Obrigado pela avaliação!")})

    # ------------------------------------------------------------------
    @staticmethod
    def _apenas_do_paciente(registros, paciente):
        """Segunda linha de defesa contra vazamento entre pacientes.

        Todo endpoint aqui usa sudo() — obrigatório, porque auth="public"
        faz o env rodar como usuário público, que não lê prontuário. O
        preço é que as regras de registro do ORM não se aplicam: o
        isolamento passa a depender de CADA domínio estar correto.

        Um domínio esquecido é uma linha a menos numa lista, e vaza
        atendimento de terceiro sem erro nenhum. Esta função filtra o
        resultado pelo paciente do token, independentemente do domínio
        que o endpoint escreveu.

        Custa uma passada em memória sobre no máximo 100 registros e
        cobre o erro mais caro que esta API pode cometer.
        """
        if not registros:
            return registros
        campo = ("paciente_id" if "paciente_id" in registros._fields
                 else None)
        if not campo:
            return registros
        return registros.filtered(lambda r: r[campo] == paciente)

    def _consulta_do_paciente(self, consulta_id, paciente):
        """Busca a consulta GARANTINDO que é do paciente do token.

        Sem esta checagem, trocar o id na URL daria acesso ao
        atendimento de qualquer um — a falha mais comum em API REST, e a
        mais fácil de explorar.

        Vem com o canal do app no contexto: remarcar (que pode criar a
        consulta nova) e pedir cancelamento partem daqui.
        """
        consulta = gz_consultas_app().browse(int(consulta_id)).exists()
        if not consulta or consulta.paciente_id != paciente:
            return None
        return consulta


# ----------------------------------------------------------------------
# Especificação OpenAPI
# ----------------------------------------------------------------------
def _op(resumo, tag, seguro=True, corpo=None, respostas=None):
    d = {
        "summary": resumo,
        "tags": [tag],
        "responses": respostas or {"200": {"description": "OK"}},
    }
    if seguro:
        d["security"] = [{"bearerAuth": []}]
    if corpo:
        d["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": {
                "type": "object", "properties": corpo}}},
        }
    return d


_TEXTO = {"type": "string"}
_INT = {"type": "integer"}

_ESPEC_OPENAPI = {
    "openapi": "3.0.3",
    "info": {
        "title": "GZ Clínica API",
        "version": "1.0.0",
        "description": (
            "API do paciente. Autenticação em duas etapas: solicite o "
            "código com CPF e data de nascimento, troque-o por um token "
            "e envie o token no header Authorization como Bearer.\n\n"
            "O token vale 180 dias, é por DISPOSITIVO e pode ser "
            "encerrado em /sessoes.\n\n"
            "Operações de escrita aceitam o cabeçalho Idempotency-Key: "
            "envie um identificador único por operação e a retentativa "
            "devolve a mesma resposta, sem duplicar nada — também quando "
            "as duas chegam ao mesmo tempo. A mesma chave numa operação "
            "diferente devolve 422 (chave_reutilizada).\n\n"
            "Horários: `data` em UTC; `data_local` no fuso da unidade da "
            "consulta."),
    },
    "servers": [{"url": "/api/v1/clinica"}],
    "components": {
        "securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer"},
        },
    },
    "paths": {
        "/acesso/solicitar": {"post": _op(
            "Envia código ao telefone cadastrado", "Autenticação",
            seguro=False,
            corpo={"cpf": _TEXTO, "data_nascimento": _TEXTO},
            respostas={"202": {"description": "Pedido aceito"},
                       "429": {"description": "Excesso de tentativas"}})},
        "/acesso/validar": {"post": _op(
            "Troca o código pelo token", "Autenticação", seguro=False,
            corpo={"cpf": _TEXTO, "data_nascimento": _TEXTO,
                   "codigo": _TEXTO},
            respostas={"200": {"description": "Token emitido"},
                       "401": {"description": "Código inválido"},
                       "410": {"description": "Código expirado"}})},
        "/perfil": {"get": _op("Dados e convênios do paciente", "Paciente")},
        "/sessoes": {"get": _op(
            "Dispositivos com acesso ativo", "Paciente")},
        "/sessoes/{sessao_id}": {"delete": _op(
            "Encerra uma sessão", "Paciente")},
        "/profissionais": {"get": _op("Equipe disponível", "Agenda")},
        "/horarios": {"get": _op("Vagas livres por profissional", "Agenda")},
        "/consultas": {
            "get": _op("Consultas do paciente", "Agenda"),
            "post": _op(
                "Agenda uma consulta", "Agenda",
                corpo={"profissional_id": _INT, "data_hora": _TEXTO,
                       "tipo_consulta_id": _INT},
                respostas={"201": {"description": "Agendada"},
                           "404": {"description": (
                               "Profissional não encontrado "
                               "(nao_encontrada): só os de /profissionais")},
                           "409": {"description": "Horário indisponível"}}),
        },
        "/consultas/{consulta_id}/reagendar": {"post": _op(
            "Reagenda uma consulta", "Agenda",
            corpo={"data_hora": _TEXTO, "motivo": _TEXTO},
            respostas={"200": {"description": (
                           "Reagendada. `consulta` é a consulta AGENDADA: "
                           "numa falta ou cancelada, uma consulta NOVA "
                           "(outro id); a original fica no histórico")},
                       "404": {"description": "Não encontrada"},
                       "409": {"description": "Estado não permite"}})},
        "/consultas/{consulta_id}/cancelar": {"post": _op(
            "Pede cancelamento (a clínica confirma)", "Agenda",
            corpo={"motivo": _TEXTO},
            respostas={"202": {"description": (
                "Pedido registrado: a consulta continua agendada e "
                "`confirmada` passa a \"desmarcou\"")}})},
        "/consultas/{consulta_id}/avaliar": {"post": _op(
            "Avalia o atendimento", "Avaliação",
            corpo={"nota": _INT, "comentario": _TEXTO})},
        "/retornos": {"get": _op(
            "Retornos indicados e não agendados", "Agenda")},
        "/documentos": {"get": _op(
            "Receitas, atestados e exames", "Documentos")},

        # **Acrescentados em 30/08/2026.** Existiam desde a Fase 3 e
        # ficaram fora da especificação — o `test_openapi_cobre_todas_
        # as_rotas` pegou na primeira execução da suíte.
        #
        # Spec desatualizada é pior que ausente: quem gera cliente a
        # partir dela recebe um contrato incompleto e descobre no
        # aplicativo.
        "/precos": {"get": _op(
            "Quanto o associado paga por procedimento", "Financeiro")},
        "/cobrancas": {"get": _op(
            "Faturas e atendimentos com valor", "Financeiro")},
    },
}

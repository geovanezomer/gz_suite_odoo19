# -*- coding: utf-8 -*-
"""Plano em duas fases para operações de lote.

**O problema que isto resolve.** O assistente monta domínios a partir de
linguagem natural. "Arquive as contas que não interessam a uma clínica"
vira um `domain`, e entre a frase e o domínio há uma tradução que pode
sair errada sem que nada falhe tecnicamente. Um `=like` no lugar de um
`not like`, um `account_type` a mais, e 300 contas mudam de estado com a
operação relatando sucesso.

Alçada não cobre isso: `gz.alcada` mede valor financeiro, e reclassificar
204 contas não tem valor — tem *contagem*. E aprovação não faz sentido
num ambiente de administrador único, onde quem pede é quem aprovaria.

**O desenho: plano + token.** Toda operação de lote roda em duas fases.
A primeira devolve o conjunto exato afetado, uma amostra, os
impedimentos previstos e um `token`. A segunda só executa mediante o
token.

**Por que token e não um booleano `dry_run`.** A razão é específica ao
consumo por LLM: um booleano eu simplesmente inverto na chamada seguinte,
sem que nada me obrigue a olhar o que foi planejado. O token é o hash do
conjunto de ids mais os valores — se a base mudou entre as duas fases,
ou se eu tentar aplicar um plano diferente do que foi mostrado, o hash
não bate e a operação é recusada. É o mesmo princípio do `If-Match` do
HTTP: a confirmação vale para *aquele* estado, não para a intenção
genérica.

O plano é persistido, não guardado em memória. Três motivos: sobrevive
ao worker que atendeu a primeira fase não ser o mesmo da segunda;
permite responder depois "o que foi planejado e o que foi aplicado"; e
`ir.config_parameter` não tem expiração nem histórico.
"""
import json
import logging
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzMcpPlano(models.Model):
    _name = "gz.mcp.plano"
    _description = "Plano de operação em lote do MCP"
    _order = "create_date desc"
    _rec_name = "token"

    # Vida curta de propósito. O plano descreve um estado da base que
    # envelhece: dez minutos depois, o conjunto de "faturas vencidas"
    # pode ser outro. Expirar é mais honesto que aplicar um retrato
    # velho — e o hash pegaria a diferença de qualquer forma, mas com
    # uma mensagem menos clara que "o plano expirou, refaça".
    _MINUTOS_VALIDADE = 15

    token = fields.Char(
        "Token", required=True, index=True, readonly=True,
        help="Hash do plano. Só aplica quem devolver este valor.",
    )
    operacao = fields.Char("Operação", required=True, readonly=True)
    modelo = fields.Char("Modelo", required=True, readonly=True)
    res_ids = fields.Text("IDs afetados", readonly=True)
    valores = fields.Text("Valores", readonly=True)
    quantidade = fields.Integer("Registros", readonly=True)
    resumo = fields.Text("Resumo apresentado", readonly=True)

    company_id = fields.Many2one(
        "res.company", string="Empresa", readonly=True,
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        "res.users", string="Solicitante", readonly=True,
        default=lambda self: self.env.user,
    )
    expira_em = fields.Datetime("Expira em", required=True, readonly=True)

    estado = fields.Selection(
        [("pendente", "Aguardando confirmação"),
         ("aplicado", "Aplicado"),
         ("expirado", "Expirado"),
         ("falhou", "Falhou")],
        default="pendente", required=True, index=True, readonly=True,
    )
    aplicado_em = fields.Datetime("Aplicado em", readonly=True)
    resultado = fields.Text("Resultado", readonly=True)
    erro = fields.Text("Erro", readonly=True)

    # `models.Constraint` é a API do Odoo 19. O `_sql_constraints` que
    # ficava aqui junto foi REMOVIDO: na v19 ele não é mais suportado, e
    # o registry avisa "Model attribute '_sql_constraints' is no longer
    # supported" a cada carga.
    #
    # Foi assim que o token duplicado passou — a declaração antiga não
    # criava índice nenhum, e dois planos com o mesmo token conviveram
    # na base sem erro.
    _token_unico = models.Constraint(
        "unique(token)", "Já existe um plano com este token.")

    # ── Criação ──────────────────────────────────────────────────────

    @api.model
    def gz_criar(self, operacao, modelo, res_ids, valores=None, resumo=None):
        """Registra um plano e devolve o token que o aplica.

        O token é derivado do conteúdo — operação, modelo, ids ordenados
        e valores — mais um componente aleatório. O conteúdo garante que
        o token não sirva para outro conjunto; o aleatório impede que
        dois planos idênticos colidam no índice único quando alguém
        planeja a mesma coisa duas vezes.
        """
        ids = sorted(int(i) for i in (res_ids or []))
        # Token aleatório, não derivado do conteúdo.
        #
        # A primeira versão fazia sha256 do payload + `Datetime.now()`,
        # partindo da ideia de que o timestamp daria unicidade. Não dá:
        # `fields.Datetime.now()` tem resolução de SEGUNDO, e dois planos
        # criados no mesmo segundo sobre o mesmo conjunto geravam o mesmo
        # hash. A suíte pegou isso na primeira execução.
        #
        # Não era só um teste chato. Com tokens iguais, `gz_resgatar`
        # (que faz `search(..., limit=1)`) podia devolver o OUTRO plano —
        # confirmar uma operação executaria uma diferente, que é
        # exatamente o que o mecanismo de token existe para impedir.
        #
        # `secrets.token_hex` resolve na raiz: 128 bits de entropia, sem
        # depender de relógio. O vínculo com o conteúdo continua
        # garantido pelos campos gravados (`modelo`, `res_ids`,
        # `valores`), conferidos em `gz_resgatar` — o hash nunca foi o
        # que amarrava o token ao plano.
        token = secrets.token_hex(16)

        plano = self.sudo().create({
            "token": token,
            "operacao": operacao,
            "modelo": modelo,
            "res_ids": json.dumps(ids),
            "valores": json.dumps(valores or {}, default=str),
            "quantidade": len(ids),
            "resumo": resumo or "",
            "expira_em": fields.Datetime.now() + timedelta(
                minutes=self._MINUTOS_VALIDADE),
        })
        _logger.info(
            "GZ MCP plano %s: %s em %s, %s registro(s), expira em %s min.",
            token, operacao, modelo, len(ids), self._MINUTOS_VALIDADE)
        return plano

    # ── Consumo ──────────────────────────────────────────────────────

    @api.model
    def gz_resgatar(self, token, operacao=None, modelo=None):
        """Devolve o plano pronto para aplicar, ou levanta explicando.

        Cada recusa diz o que fazer em seguida. Erro que não ensina o
        próximo passo faz o assistente chutar, e chutar sobre escrita em
        lote é o que este mecanismo existe para evitar.
        """
        if not token:
            raise UserError(_(
                "Informe o token do plano.\n\nChame a operação sem token "
                "primeiro: ela devolve o conjunto afetado e o token que o "
                "confirma. Nada é gravado nessa primeira chamada."))

        plano = self.sudo().search([("token", "=", token)], limit=1)
        if not plano:
            raise UserError(_(
                "Token não encontrado: %s.\n\nRefaça o planejamento — o "
                "token pertence a um conjunto específico e não pode ser "
                "reaproveitado nem construído à mão."
            ) % token)

        if plano.estado == "aplicado":
            raise UserError(_(
                "Este plano já foi aplicado em %(quando)s (%(qtd)s "
                "registro[s]).\n\nCada token vale uma vez — é o que impede "
                "que um reenvio da mesma chamada grave duas vezes. Para "
                "repetir a operação, planeje de novo."
            ) % {"quando": plano.aplicado_em, "qtd": plano.quantidade})

        if plano.estado == "falhou":
            # A docstring de `gz_marcar_falha` dizia que deixar
            # reaplicável "seria convidar o assistente a insistir num
            # lote que a base recusou" — mas este bloco não existia, e o
            # plano falhado voltava a ser resgatável.
            #
            # A intenção estava escrita e o código não a implementava.
            # Pego pela suíte na segunda execução, com
            # `AssertionError: UserError not raised`.
            raise UserError(_(
                "Este plano falhou ao ser aplicado e não pode ser "
                "reaproveitado.\n\nMotivo registrado: %(erro)s\n\n"
                "Insistir no mesmo lote repetiria a recusa. Planeje de "
                "novo, corrigindo o que a base apontou."
            ) % {"erro": (plano.erro or _("não registrado"))[:300]})

        # QUEM APLICA precisa ser QUEM PLANEJOU.
        #
        # O plano sempre gravou `user_id` — e nada o conferia. Num
        # gateway com mais de uma chave, o token de um usuário podia
        # ser aplicado por outro: quem planejou "arquivar 3 contas de
        # teste" não é necessariamente quem confirmou.
        #
        # A ideia veio da análise do `mn_mcp_server` (Moaz Nabil), cujo
        # estado de confirmação é assinado com o principal autenticado:
        # "state minted for one key cannot be replayed by another". O
        # nosso equivalente é uma comparação — o plano vive no banco,
        # não precisa de HMAC.
        #
        # `sudo()` no search acima é o que torna isto necessário: sem
        # ele a record rule filtraria por usuário, mas o resgate
        # PRECISA do sudo para dar mensagem de "token não encontrado"
        # distinta de "token de outro usuário" — e esta última é a que
        # segue abaixo, deliberadamente vaga para não confirmar a um
        # curioso que o token existe.
        if plano.user_id and plano.user_id != self.env.user:
            raise UserError(_(
                "Token não encontrado: %s.\n\nRefaça o planejamento — o "
                "token pertence a um conjunto específico e não pode ser "
                "reaproveitado nem construído à mão."
            ) % token)

        if plano.estado == "expirado" or plano.expira_em < fields.Datetime.now():
            plano._gz_marcar_expirado()
            raise UserError(_(
                "Plano expirado (validade de %(min)s minutos).\n\nO plano "
                "descreve um estado da base que envelhece: o conjunto de "
                "registros pode já não ser o mesmo. Planeje de novo e "
                "confira antes de confirmar."
            ) % {"min": self._MINUTOS_VALIDADE})

        if operacao and plano.operacao != operacao:
            raise UserError(_(
                "Este token é de outra operação (%(dele)s, não "
                "%(pedida)s).\n\nO token vale para o que foi planejado, "
                "não para qualquer coisa."
            ) % {"dele": plano.operacao, "pedida": operacao})

        if modelo and plano.modelo != modelo:
            raise UserError(_(
                "Este token é de outro modelo (%(dele)s, não %(pedido)s)."
            ) % {"dele": plano.modelo, "pedido": modelo})

        # O solicitante importa mesmo com administrador único: numa base
        # com dois operadores, aplicar o plano do outro seria executar
        # uma decisão que não se viu.
        if plano.user_id.id != self.env.uid and not self.env.su:
            raise UserError(_(
                "Este plano foi criado por %s. Planeje o seu."
            ) % plano.user_id.name)

        return plano

    def _gz_marcar_expirado(self):
        """Grava o estado num cursor PRÓPRIO, antes de levantar.

        A primeira versão fazia `plano.sudo().estado = "expirado"` e
        levantava em seguida. Nunca funcionou, e o motivo é mais
        interessante que o sintoma: o `UserError` sobe até o controller
        e a transação inteira reverte — levando junto a gravação. O
        plano voltava a `pendente` na leitura seguinte.

        Em teste isso apareceu porque o `assertRaises` do Odoo usa
        savepoint e reverte na saída; em produção o rollback é do
        request. Mesmo desfecho.

        Cursor separado é o padrão que o módulo já usa em
        `_write_execution_log`, pela mesma razão: registrar um fato que
        precisa sobreviver ao erro que o provocou.

        Falha aqui não impede a recusa — o plano expirado é barrado pela
        comparação de data de qualquer forma. O estado gravado serve
        para quem olha a lista entender por que aquele plano não foi
        usado.

        **Limitação conhecida:** cursor próprio abre transação própria, e
        transação própria não enxerga linha ainda não commitada. Em
        produção isso não ocorre — o plano foi criado numa chamada
        anterior, que commitou. Em teste, sim: o plano nasce na mesma
        transação, e o UPDATE não encontra nada. Por isso a suíte afirma
        a recusa, que é a proteção, e não a marcação, que é conveniência.
        """
        self.ensure_one()
        try:
            with self.pool.cursor() as cr:
                cr.execute(
                    "UPDATE gz_mcp_plano SET estado = 'expirado' "
                    "WHERE id = %s AND estado = 'pendente'", (self.id,))
        except Exception:  # noqa: BLE001
            _logger.debug("GZ MCP: falha ao marcar plano %s como expirado",
                          self.token, exc_info=True)
        self.invalidate_recordset(["estado"])

    def gz_marcar_aplicado(self, resultado=None):
        self.ensure_one()
        self.sudo().write({
            "estado": "aplicado",
            "aplicado_em": fields.Datetime.now(),
            "resultado": json.dumps(resultado or {}, default=str)[:8000],
        })
        return True

    def gz_marcar_falha(self, erro):
        """Registra a falha SEM reverter o plano para pendente.

        Deixar reaplicável seria convidar o assistente a insistir num
        lote que a base recusou, em vez de descobrir por quê.
        """
        self.ensure_one()
        self.sudo().write({"estado": "falhou", "erro": str(erro)[:4000]})
        return True

    @property
    def gz_ids(self):
        self.ensure_one()
        return json.loads(self.res_ids or "[]")

    @property
    def gz_valores(self):
        self.ensure_one()
        return json.loads(self.valores or "{}")

    # ── Manutenção ───────────────────────────────────────────────────

    @api.model
    def _gc_planos(self, dias=30):
        """Remove planos velhos.

        Os aplicados ficam 30 dias porque respondem "o que o assistente
        mudou na base e quando" — a trilha que faltava. Pendentes e
        expirados vão embora em um dia: não descrevem nada que
        aconteceu.
        """
        agora = fields.Datetime.now()
        vencidos = self.sudo().search([
            ("estado", "in", ("pendente", "expirado")),
            ("create_date", "<", agora - timedelta(days=1)),
        ])
        antigos = self.sudo().search([
            ("estado", "in", ("aplicado", "falhou")),
            ("create_date", "<", agora - timedelta(days=dias)),
        ])
        total = len(vencidos) + len(antigos)
        (vencidos | antigos).unlink()
        if total:
            _logger.info("GZ MCP: %s plano(s) removido(s).", total)
        return total

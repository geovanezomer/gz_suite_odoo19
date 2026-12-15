# -*- coding: utf-8 -*-
"""Notificação do portal — mensagem de via única para o associado.

**Por que existe.** A clínica fala com o paciente por WhatsApp, e o
portal não falava nada. Quem entra no portal não sabe se a receita
saiu, se a fatura venceu, se o chamado foi respondido — descobre pelo
WhatsApp, ou não descobre.

**Via única, e isso é decisão.** Notificação não é conversa: o paciente
lê, clica e resolve. Resposta tem lugar próprio — o chamado de suporte,
onde há responsável e prazo. Misturar os dois criaria uma caixa de
entrada que ninguém do outro lado se compromete a ler, que é a pior
combinação possível.

**Imutável depois de criada**, no mesmo padrão de
`gz.clinica.acesso.log`. O que o sistema disse ao paciente não se
reescreve: numa reclamação, a pergunta é o que foi comunicado e quando.
Só `estado` e `lida_em` mudam — e por método próprio, não por `write`
solto.

**Não duplica a régua do WhatsApp.** `gz.clinica.whatsapp.rule` já tem
gatilho por evento e por data, filtro por tipo de visita e por
destinatário, e o cron que materializa. O portal entra como mais um
CANAL da mesma régua — duas réguas divergiriam na primeira alteração, e
o paciente receberia WhatsApp de uma regra e notificação de outra.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: Quantos dias uma notificação fica no portal.
#:
#: Noventa, lida ou não. O registro de que a mensagem foi ENVIADA vive
#: em `gz.clinica.whatsapp.message`, com `sent_at` e id do provedor —
#: esta tabela é a cópia de leitura, e cópia de leitura antiga só
#: empurra o recente para baixo.
DIAS_RETENCAO = 90

#: Quantas aparecem na lista do portal.
#:
#: Dez, e não cem: a lista existe para o associado ver o que perdeu,
#: não para consultar histórico. Quem precisa de mais tem a conversa do
#: WhatsApp, que é onde a mensagem chegou primeiro.
LIMITE_LISTA = 10


class GzClinicaNotificacao(models.Model):
    _name = "gz.clinica.notificacao"
    _description = "Notificação do portal do associado"
    _order = "create_date desc, id desc"
    _rec_name = "titulo"

    paciente_id = fields.Many2one(
        "res.partner", string="Para", required=True, index=True,
        ondelete="cascade",
        help="Quem recebe. O titular vê também as dos dependentes.")
    titulo = fields.Char(required=True)
    corpo = fields.Text(
        help="Uma ou duas frases. Notificação longa não é lida — o "
             "detalhe fica na tela para onde ela leva.")
    tipo = fields.Selection(
        [("consulta", "Consulta"),
         ("financeiro", "Financeiro"),
         ("documento", "Documento"),
         ("plano", "Plano"),
         ("suporte", "Suporte"),
         ("sistema", "Sistema")],
        default="sistema", required=True,
        help="Decide o ícone e a cor. Não é categoria de arquivo — é o "
             "que o associado precisa reconhecer de relance.")
    url = fields.Char(
        string="Leva para",
        help="Notificação que não leva a lugar nenhum obriga o "
             "associado a caçar a tela sozinho.")
    estado = fields.Selection(
        [("nao_lida", "Não lida"), ("lida", "Lida"),
         ("arquivada", "Arquivada")],
        default="nao_lida", required=True, index=True)
    lida_em = fields.Datetime(readonly=True)

    #: De onde veio. Rastreia sem criar dependência: guarda o nome do
    #: modelo em texto, então uma notificação sobrevive à desinstalação
    #: do módulo que a originou.
    origem_model = fields.Char(string="Modelo de origem", readonly=True)
    origem_id = fields.Integer(string="ID de origem", readonly=True)
    #: A régua de origem, quando a notificação espelha uma mensagem.
    #:
    #: **`Char`, e não `Many2one`.** O modelo `gz.clinica.whatsapp.rule`
    #: vive no `gz_clinica_whatsapp`, do qual o `gz_portal` NÃO depende
    #: — e um `Many2one` para comodel ausente derruba o registry inteiro
    #: com `AssertionError: unknown comodel_name`. Não degrada: a base
    #: não sobe.
    #:
    #: Eu mesmo argumentei para não acoplar os dois módulos e deixei o
    #: acoplamento passar neste campo. Aconteceu em 30/08/2026.
    #:
    #: O vínculo forte fica na PONTE (`gz_portal_whatsapp`), que depende
    #: dos dois e pode declarar o Many2one com segurança. Aqui guardamos
    #: só o rastro, que é o que o portal precisa.
    regra_ref = fields.Char(
        string="Régua de origem", readonly=True,
        help="Nome da régua que gerou a mensagem espelhada. Vazio "
             "quando a notificação veio de um evento direto do sistema.")

    company_id = fields.Many2one(
        "res.company", required=True, index=True,
        default=lambda self: self.env.company)

    # `models.Constraint`, não `_sql_constraints`: na v19 o segundo não
    # cria o índice e o registry só avisa. A unicidade aqui evita a
    # mesma notificação duas vezes quando o cron roda em dois workers.
    _sem_duplicata = models.Constraint(
        "unique(paciente_id, origem_model, origem_id, titulo)",
        "Esta notificação já foi enviada a este associado.")

    # ------------------------------------------------------------------
    # Imutabilidade
    # ------------------------------------------------------------------
    #: Os únicos campos que mudam depois de criada.
    _GZ_MUTAVEIS = {"estado", "lida_em"}

    def write(self, vals):
        """O que o sistema disse ao associado não se reescreve.

        Numa reclamação, a pergunta é o que foi comunicado e quando —
        e uma notificação editável não responde isso.

        `estado` e `lida_em` passam porque são o registro da LEITURA,
        não do conteúdo. Mesmo padrão de `gz.clinica.acesso.log`, que
        já resolvia isto para o acesso ao prontuário.
        """
        proibidos = set(vals) - self._GZ_MUTAVEIS
        if proibidos:
            raise UserError(_(
                "Notificação já enviada não pode ser alterada (%s). "
                "Se a informação mudou, envie uma nova — o associado "
                "precisa ver que houve correção."
            ) % ", ".join(sorted(proibidos)))
        return super().write(vals)

    def unlink(self):
        """Expurgo é por retenção e por idade, no cron — não à mão.

        Apagar uma notificação específica é o que se faria para esconder
        que ela foi enviada.
        """
        if not self.env.context.get("gz_expurgo_retencao"):
            raise UserError(_(
                "Notificações não podem ser excluídas individualmente. "
                "O expurgo por retenção é feito pelo cron, por idade."))
        return super().unlink()

    # ------------------------------------------------------------------
    # Criação
    # ------------------------------------------------------------------

    #: A cor da tira lateral, por tipo de notificação.
    #:
    #: **Estava no template como dicionário literal** dentro de
    #: `t-attf-class`, e o compilador QWeb do Odoo 19 recusa:
    #: `ValueError: Can not compile expression`.
    #:
    #: Três casos falhavam, e a página inteira quebrava — não degrada,
    #: não some. Nunca apareceu em uso porque a seção de notificações
    #: só renderiza quando há notificação com tipo preenchido.
    gz_cor = fields.Char(
        string="Cor da tira", compute="_compute_gz_cor",
        help="Uso interno da casca do portal.")

    #: Vermelho para dinheiro, verde para o que é rotina, âmbar para o
    #: que pede resposta. Dicionário no PYTHON, onde ele compila.
    _CORES = {
        "financeiro": "tijolo",
        "consulta": "verde",
        "documento": "verde",
        "suporte": "ambar",
        "plano": "ambar",
    }

    @api.depends("tipo")
    def _compute_gz_cor(self):
        for rec in self:
            rec.gz_cor = self._CORES.get(rec.tipo, "verde")

    @api.model
    def gz_notificar(self, paciente, titulo, corpo="", tipo="sistema",
                     url=None, origem=None, regra=None):
        """Cria a notificação, sem repetir o que já foi dito.

        Devolve o registro, ou vazio quando já existia — e não levanta.
        Um aviso duplicado não é erro que justifique derrubar o processo
        que o gerou: o cron da régua roda de hora em hora, e cada
        rodada tentaria criar o mesmo aviso.

        `origem` é um recordset; guardamos modelo e id em texto para a
        notificação sobreviver ao registro que a originou.
        """
        if not paciente:
            return self.browse()
        vals = {
            "paciente_id": paciente.id,
            "titulo": titulo,
            "corpo": corpo or "",
            "tipo": tipo,
            "url": url or "",
            # `display_name` e não o id: guardamos o rastro sem
            # depender do modelo existir nesta instalação.
            "regra_ref": regra.display_name if regra else False,
            "company_id": (origem.company_id.id
                           if origem and "company_id" in origem._fields
                           and origem.company_id
                           else self.env.company.id),
        }
        if origem:
            vals["origem_model"] = origem._name
            vals["origem_id"] = origem.id

        # `savepoint` em volta do create: a constraint de unicidade é a
        # defesa contra duplicata entre workers, e uma violação dela não
        # pode abortar a transação inteira de quem chamou.
        try:
            with self.env.cr.savepoint():
                return self.sudo().create(vals)
        except Exception:  # noqa: BLE001
            _logger.debug(
                "gz_portal: notificação já existia para %s (%s).",
                paciente.display_name, titulo)
            return self.browse()

    # ------------------------------------------------------------------
    # Leitura
    # ------------------------------------------------------------------
    def gz_marcar_lida(self):
        """Marca como lida, sem regravar as que já estavam.

        `filtered` antes do `write` evita reescrever `lida_em` de uma
        notificação lida ontem quando o associado reabre a lista — a
        data tem que ser a da PRIMEIRA leitura.
        """
        pendentes = self.filtered(lambda n: n.estado == "nao_lida")
        if pendentes:
            pendentes.sudo().write({
                "estado": "lida", "lida_em": fields.Datetime.now()})
        return True

    @api.model
    def gz_do_associado(self, parceiro, limite=None, so_nao_lidas=False):
        """As notificações do titular E dos dependentes.

        O titular responde pelos dependentes e agenda por eles — um
        portal que só mostrasse as dele obrigaria a ligar para a
        recepção, que é o custo que o portal existe para eliminar.
        """
        dominio = [("paciente_id", "in",
                    [parceiro.id] + parceiro.gz_dependente_ids.ids),
                   ("estado", "!=", "arquivada")]
        if so_nao_lidas:
            dominio.append(("estado", "=", "nao_lida"))
        return self.sudo().search(dominio, limit=limite)

    @api.model
    def gz_contar_nao_lidas(self, parceiro):
        return self.sudo().search_count([
            ("paciente_id", "in", [parceiro.id] + parceiro.gz_dependente_ids.ids),
            ("estado", "=", "nao_lida"),
        ])

    # ------------------------------------------------------------------
    @api.model
    def _cron_gz_expurgar(self, dias=DIAS_RETENCAO, teto=5000):
        """Remove notificações lidas antigas.

        Teto por rodada pela razão de sempre: `search` sem `limit` numa
        tabela que acumulou anos carrega tudo em memória, de madrugada,
        quando ninguém está olhando.

        **Apaga por IDADE, lida ou não** — regra definida em
        30/08/2026: notificação com mais de 90 dias some.

        Minha versão anterior poupava as não lidas, com o argumento de
        que "aviso que ninguém viu precisa continuar visível". O
        argumento está errado para ESTE conteúdo: aqui a notificação
        espelha o WhatsApp, que o paciente recebeu de qualquer forma. E
        um lembrete de consulta de três meses atrás não vira útil por
        não ter sido aberto — vira lixo que empurra o recente para
        baixo.

        O que precisa de retenção longa é o registro de que a mensagem
        FOI ENVIADA, e isso vive em `gz.clinica.whatsapp.message`, com
        `sent_at` e id do provedor. A notificação é a cópia de leitura.
        """
        limite = fields.Datetime.subtract(fields.Datetime.now(), days=dias)
        antigas = self.sudo().with_context(
            gz_expurgo_retencao=True).search([
                ("create_date", "<", limite),
            ], limit=teto)
        quantas = len(antigas)
        if quantas:
            antigas.unlink()
            _logger.info(
                "gz_portal: %s notificação(ões) expurgada(s) após %s "
                "dias.", quantas, dias)
        return True

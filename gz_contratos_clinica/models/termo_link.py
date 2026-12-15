# -*- coding: utf-8 -*-
"""Link dos termos assinados da unidade (página por token, sem login).

Para as secretárias sem usuário no Odoo verem e baixarem os termos assinados (adesão, inclusão,
exclusão, cancelamento) da unidade delas (decisao_admin §2.3, §2.6, §2.10; decisão 7 do
coordenador). O controller fica em `controllers/termos_publico.py`.

**O link é credencial de dado pessoal completo.** O PDF baixado traz CPF, nascimento e UC do
titular e de cada dependente, inclusive de menores (`contrato_clinica.py`). Daí as regras deste
arquivo, todas do dono (decisoes_dono.md 2 e 3):

- o token (256 bits, `secrets.token_urlsafe(32)`) NUNCA fica gravado: só a impressão SHA-256
  (`gz_base.gz_hash_token`, campo só do administrador) e os 4 últimos caracteres. A URL aparece
  UMA vez, no assistente que abre ao gerar — e nem lá fica gravada (vai no contexto da ação; o
  "Copiei" fecha sem salvar). Perdeu: "Gerar novo link", e o anterior para na hora;
- validade de 90 dias (no máximo 365 a partir de hoje), revogação que vale na próxima requisição,
  inclusive de quem já está com a página aberta; revogado não volta pelo "desarquivar";
- sem PIN: registro IMUTÁVEL de acessos, buscas, downloads e recusas, limite de recusas por IP e
  teto de downloads por hora;
- 7 dias antes de vencer, atividade a quem gerou o endereço ("O link de Ana vence em 24/10 —
  Prorrogar", onda c1, achado M11): o link que vence calado deixa a secretária com a página neutra
  sem saber por quê. Prorrogar fecha a atividade; revogar a apaga.

A unidade do termo é a do CONVÊNIO (`convenio_company_id`) e não `gz.contrato.company_id`: termo
de inclusão feito pelo site já nasceu na empresa do site (A3) — filtrar pela empresa do termo
vazaria para a secretária de outra unidade (cada CNPJ é um controlador). Convênio "válido em
todas" (sem filial): vale a empresa do termo.

**Um link, várias unidades** (PAR2, entrega 1710b, pedido do dono de 17/10/2026): `company_ids`
no lugar da unidade única — a secretária que cobre a outra, ou o Comercial com todas, para a visão
360 dos contratos. A regra de sempre vale POR CONJUNTO: tudo o que comparava com "a unidade do
link" passa a ser "unidade ∈ unidades do link" (termos, parados, download, reenvio, WhatsApp,
registro); a página ganha o seletor "Unidade", que só aceita unidades do link (valor forjado é
ignorado: nunca amplia). `company_id` ficou como leitura de compatibilidade (a unidade quando o
link tem UMA) — sem coluna: não há dois campos que possam divergir.

**FD1** (entrega 1710d): a aba dos parados como extensão do CRM — a faixa do gargalo (o filtro
`estagio` do gancho `_gz_parados_pagina`) e o painel "Notas e histórico" de cada linha (ganchos
`_gz_parados_notas`, `_gz_parados_anotar` e `_gz_parados_whatsapp_lead`; padrão None: sem o
autoatendimento, as rotas novas dão a página neutra). Registro: "anotou" (no teto das ações) e
"viu_notas" (teto próprio de 300 por hora), os dois guardados 12 meses.

**FG1** (entrega 1910b): a aba dos ASSINADOS ganha, ao lado do "Baixar PDF", o WhatsApp e o ícone
das Notas, como a dos parados — a linha é o termo (referência "t<id>"), só os da aba daquele link
(`_gz_termo_da_aba`). Ganchos `_gz_assinados_acoes/_whatsapp/_notas/_anotar` (padrão vazio/None:
sem o autoatendimento, nenhum botão e as rotas dão a página neutra); download, hash, verificação e
a lista não mudam.
"""
import calendar
import hmac
import logging
import re
import secrets
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request
from odoo.tools.misc import consteq, hmac as hmac_do_servidor

from odoo.addons.gz_base.models.gz_token import gz_hash_token
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

VALIDADE_PADRAO_DIAS = 90
VALIDADE_MAXIMA_DIAS = 365
ACOES_LOG = [("abriu", "Abriu"), ("buscou", "Buscou"), ("baixou", "Baixou"),
             ("negado", "Recusado"), ("limite", "Acima do limite"),
             # Aba "Contratos parados" (PAR1, 17/10/2026): atos sobre um pedido parado.
             ("reenviou", "Reenviou o link"), ("whatsapp", "Abriu o WhatsApp"),
             # FD1 (entrega 1710d): o painel "Notas e histórico" da linha (pedido ou lead do CRM).
             ("anotou", "Fez uma anotação"), ("viu_notas", "Abriu as notas")]
#: Os quatro termos da clínica. Sem este filtro entrariam contratos de RH, que também passam pelo
#: gz_sign (e o Cofre de lá os inclui — por isso a página não é do gz_sign).
EFEITOS_PAGINA = ("adesao", "inclusao", "exclusao", "cancelamento")
#: Retenção do registro (decisao_admin §1.3): o que prova acesso a dado fica 12 meses (o Marco
#: Civil pede 6); recusa e limite, que só servem contra varredura, 30 dias.
RETENCAO_MESES = {"abriu": 12, "buscou": 12, "baixou": 12, "reenviou": 12, "whatsapp": 12,
                  "anotou": 12, "viu_notas": 12}
RETENCAO_DIAS = {"negado": 30, "limite": 30}
#: Bloqueio do IP: 10 recusas NA ENTRADA pelo token em 15 min. As recusas de dentro de uma sessão
#: aberta (`na_sessao`) não contam (onda c1): na clínica, todas as recepções saem pelo mesmo IP.
RECUSAS_POR_IP = 10
JANELA_RECUSAS = timedelta(minutes=15)
#: Aviso de vencimento (onda c1, M11): quantos dias antes, e o teto de links por rodada.
AVISO_VENCIMENTO_DIAS = 7
AVISO_VENCIMENTO_POR_RODADA = 200
DOWNLOADS_POR_HORA = 60
#: O que conta no teto da hora (PAR1): download, reenvio do link e clique no WhatsApp de um pedido
#: parado — os três tiram dado (ou mandam mensagem) a partir do link; o teto é um só. Desde a PAR2
#: (achado P2 da auditoria da par1), também a RECUSA do link na sessão (id de termo ou de pedido
#: fora do link): sem isto, uma sessão varrendo ids gravava um "Recusado" por tentativa, sem fim.
#: Desde a FD1, também a anotação gravada pela página (escreve no chatter do Odoo).
ATOS_COM_TETO = ("baixou", "reenviou", "whatsapp", "negado", "anotou")
#: FD1 (entrega 1710d): abrir o painel das notas tem teto PRÓPRIO, fora do de 60 — é leitura (a
#: recepção trabalha a fila abrindo uma linha atrás da outra), mas o histórico é o que um link vazado
#: raspa: 300 aberturas por hora por link.
NOTAS_POR_HORA = 300
#: FD1: o tamanho máximo de uma anotação feita pela página (o formulário e o gancho conferem).
NOTA_MAX = 1000
#: FD2b: a assinatura da linha no formulário das notas — o escopo do HMAC do servidor
#: (`odoo.tools.misc.hmac`, chave `database.secret`) e quanto tempo ela vale.
ESCOPO_ASSINATURA_LINHA = "gz_contratos_clinica.termos.nota_linha"
ASSINATURA_LINHA_SEGUNDOS = 24 * 3600
#: tolerância para um relógio adiantado entre a emissão e a conferência (o carimbo é do servidor)
ASSINATURA_LINHA_FOLGA = 300
#: o HMAC da assinatura: SHA-256 em hexadecimal minúsculo (`odoo.tools.misc.hmac`)
_HMAC_HEX = re.compile(r"[0-9a-f]{64}")
#: Acima do teto, só os primeiros "Acima do limite" da hora vão para o registro (PAR2, P2): o 429
#: continua, mas a tabela não cresce uma linha por requisição — o aviso a quem gerou o link já saiu.
LIMITES_REGISTRADOS_POR_HORA = 10
#: Gravados só pelo próprio fluxo (gerar, revogar): pela tela, API ou importação, trocar a
#: impressão escolheria o token; limpar a revogação ressuscitaria um endereço que vazou.
CAMPOS_DO_FLUXO = {"token_hash", "token_dica", "gerado_em", "gerado_por", "revogado_em",
                   "revogado_por"}


def _so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


class GzTermoLink(models.Model):
    _name = "gz.termo.link"
    _description = "Link dos termos assinados"
    # Chatter: quem gerou, prorrogou ou revogou fica na história do link; e a atividade do teto
    # de downloads precisa de um registro com `mail.activity.mixin` para morar.
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name, id"

    name = fields.Char(
        "Para quem", required=True,
        help="Para quem é o link, ex.: Ana — recepção MFU. Um link por pessoa: revogar o de uma "
             "não derruba o de outra.")
    company_ids = fields.Many2many(
        "res.company", "gz_termo_link_company_rel", "link_id", "company_id", "Unidades",
        required=True, default=lambda self: self.env.company,
        help="A página mostra só os termos e os contratos parados destas unidades (a unidade do "
             "convênio do termo). Uma secretária: a unidade dela; quem cobre outra unidade, ou o "
             "Comercial, várias. Com mais de uma, a página ganha o seletor \"Unidade\". Incluir ou "
             "tirar unidade vale na hora para quem já tem o link (o endereço continua o mesmo) e "
             "fica no histórico do link. Só inclui quem tem a unidade marcada no seletor de "
             "empresas.")
    company_id = fields.Many2one(
        "res.company", "Unidade (única)", compute="_compute_company_id",
        search="_search_company_id",
        help="A unidade quando o link tem UMA só; vazio quando tem várias. Compatibilidade com "
             "a 19.0.2.9.0 (um link, uma unidade): gravar aqui troca as unidades do link por "
             "esta. Quem manda é \"Unidades\".")
    token_hash = fields.Char(
        "Impressão do token", size=64, index=True, readonly=True, copy=False,
        groups="base.group_system",
        help="Impressão SHA-256 do token. O endereço não fica guardado: aparece uma vez, ao gerar.")
    token_dica = fields.Char(
        "Final do link", size=4, readonly=True, copy=False,
        help="Os 4 últimos caracteres do link, para reconhecê-lo na lista.")
    gerado_em = fields.Datetime(
        "Gerado em", readonly=True, copy=False,
        help="Quando o endereço atual foi gerado.")
    gerado_por = fields.Many2one(
        "res.users", "Gerado por", readonly=True, copy=False,
        help="Quem gerou o endereço atual.")
    expira_em = fields.Datetime(
        "Vale até", required=True,
        default=lambda self: fields.Datetime.now() + timedelta(days=VALIDADE_PADRAO_DIAS),
        help="Depois disto o link não abre. 'Prorrogar' soma 90 dias sem trocar o endereço "
             "(máximo de 365 dias a partir de hoje).")
    active = fields.Boolean(
        "Ativo", default=True,
        help="Revogado (arquivado): para de abrir na hora, inclusive em quem já estava com a "
             "página aberta.")
    revogado_em = fields.Datetime(
        "Revogado em", readonly=True, copy=False,
        help="Quando e por quem foi revogado.")
    revogado_por = fields.Many2one(
        "res.users", "Revogado por", readonly=True, copy=False,
        help="Quando e por quem foi revogado.")
    vencimento_avisado_em = fields.Datetime(
        "Vencimento avisado em", readonly=True, copy=False,
        help="Quando quem gerou o link foi avisado (atividade) de que ele vence em 7 dias. Um "
             "aviso por validade: prorrogar ou mudar a validade zera e fecha a atividade.")
    log_ids = fields.One2many(
        "gz.termo.link.log", "link_id", "Registro de acesso",
        help="Acessos, buscas, downloads e tentativas recusadas.")
    acessos_count = fields.Integer(
        "Acessos", compute="_compute_contagens",
        help="Contagens do registro de acessos.")
    downloads_count = fields.Integer(
        "Downloads", compute="_compute_contagens",
        help="Contagens do registro de acessos.")
    ultimo_acesso_em = fields.Datetime(
        "Último acesso", compute="_compute_contagens",
        help="Contagens do registro de acessos.")
    situacao = fields.Selection(
        [("sem_endereco", "Sem endereço"), ("ativo", "Ativo"), ("vencido", "Vencido"),
         ("revogado", "Revogado")], "Situação", compute="_compute_situacao",
        help="Sem endereço: ainda não foi gerado. Vencido: passou da validade (Prorrogar volta "
             "a abrir com o mesmo endereço). Revogado: só volta com um endereço novo.")

    _token_hash_unico = models.Constraint("unique(token_hash)", "Token repetido.")

    @api.depends("company_ids")
    def _compute_company_id(self):
        for link in self:
            link.company_id = link.company_ids if len(link.company_ids) == 1 else False

    def _search_company_id(self, operator, value):
        return [("company_ids", operator, value)]

    @api.constrains("company_ids")
    def _check_company_ids(self):
        for link in self:
            if not link.company_ids:
                raise ValidationError(self.env._(
                    "Escolha ao menos uma unidade para o link de %(nome)s.", nome=link.name))

    @api.constrains("expira_em")
    def _check_expira_em(self):
        teto = fields.Datetime.now() + timedelta(days=VALIDADE_MAXIMA_DIAS)
        for link in self:
            if link.expira_em and link.expira_em > teto:
                raise ValidationError(self.env._(
                    "O link vale no máximo %(dias)s dias a partir de hoje.",
                    dias=VALIDADE_MAXIMA_DIAS))

    def _compute_contagens(self):
        """Uma leitura agrupada para o conjunto (sem consulta por linha)."""
        contagem = {}
        ultimo = {}
        if self.ids:
            grupos = self.env["gz.termo.link.log"].sudo()._read_group(
                [("link_id", "in", self.ids), ("acao", "in", ("abriu", "buscou", "baixou"))],
                groupby=["link_id", "acao"], aggregates=["__count", "create_date:max"])
            for link, acao, total, quando in grupos:
                contagem[(link.id, acao)] = total
                if quando and (not ultimo.get(link.id) or quando > ultimo[link.id]):
                    ultimo[link.id] = quando
        for link in self:
            link.acessos_count = contagem.get((link.id, "abriu"), 0)
            link.downloads_count = contagem.get((link.id, "baixou"), 0)
            link.ultimo_acesso_em = ultimo.get(link.id, False)

    @api.depends("active", "expira_em", "gerado_em")
    def _compute_situacao(self):
        agora = fields.Datetime.now()
        for link in self:
            if not link.active:
                link.situacao = "revogado"
            elif not link.gerado_em:
                link.situacao = "sem_endereco"
            elif link.expira_em and link.expira_em <= agora:
                link.situacao = "vencido"
            else:
                link.situacao = "ativo"

    # ── gravação ────────────────────────────────────────────────────────
    @staticmethod
    def _gz_vals_unidades(vals):
        """Compatibilidade: `company_id` (a unidade única da 19.0.2.9.0) vira `company_ids`."""
        if "company_id" not in vals:
            return vals
        vals = dict(vals)
        empresa = vals.pop("company_id")
        if empresa and "company_ids" not in vals:
            vals["company_ids"] = [Command.set([empresa])]
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._gz_vals_unidades(vals) for vals in vals_list])

    def write(self, vals):
        vals = self._gz_vals_unidades(vals)
        interno = gz_marca(self.env, "gz_termo_link_interno")
        if not interno and CAMPOS_DO_FLUXO & set(vals):
            raise UserError(self.env._(
                "O endereço e a revogação do link são gravados pelos botões (Gerar novo link, "
                "Revogar) — nunca à mão."))
        # As unidades de antes, para conferir e registrar DEPOIS de gravar: os comandos do
        # Many2many (set, link, unlink) só se resolvem gravando — e o erro desfaz a gravação.
        antes = {link.id: link.company_ids for link in self} if "company_ids" in vals else {}
        alvo = self
        if not interno and "active" in vals:
            if vals["active"] and self.filtered(lambda link: not link.active):
                raise UserError(self.env._(
                    "Link revogado não volta a abrir com o mesmo endereço, que pode ter vazado. "
                    "Use \"Gerar novo link\": o endereço novo aparece uma vez."))
            if not vals["active"]:
                # "Arquivar" pela tela é revogar: registra quando e quem.
                vals = dict(vals, revogado_em=fields.Datetime.now(), revogado_por=self.env.uid)
                alvo = self.with_context(gz_termo_link_interno=MARCA)
        if "expira_em" in vals and "vencimento_avisado_em" not in vals:
            # Validade nova: o aviso de vencimento vale de novo, 7 dias antes da data nova.
            vals = dict(vals, vencimento_avisado_em=False)
        resultado = super(GzTermoLink, alvo).write(vals)
        if antes:
            self._gz_unidades_mudaram(antes)
        if "expira_em" in vals or ("active" in vals and not vals["active"]):
            self._gz_vencimento_fechar_aviso()
        return resultado

    def _gz_unidades_mudaram(self, antes):
        """Depois de gravar `company_ids`: confere quem incluiu e registra no histórico do link.

        Incluir e tirar valem para o link já entregue, SEM trocar o endereço (pedido do dono:
        "caso uma falte a outra pode cobrir") — a página mostra a unidade nova (ou deixa de
        mostrar a tirada) na próxima requisição. Só grava quem enxerga TODAS as unidades
        envolvidas: as de antes já passaram pela regra de empresa (o `write` confere o registro
        antes de gravar); as incluídas têm de estar entre as empresas marcadas de quem grava —
        senão o link sairia do alcance dele com mais do que ele vê. O erro desfaz a gravação."""
        quem = self.env.user
        for link in self:
            anteriores = antes.get(link.id, link.company_ids.browse())
            incluidas = link.company_ids - anteriores
            tiradas = anteriores - link.company_ids
            if not (incluidas or tiradas):
                continue
            fora = incluidas - self.env.companies
            if fora and not self.env.su:
                raise AccessError(self.env._(
                    "Para incluir %(unidades)s no link de %(nome)s, marque essa unidade no seletor "
                    "de empresas: só quem enxerga todas as unidades do link pode gravá-lo.",
                    unidades=", ".join(fora.mapped("name")), nome=link.name))
            partes = []
            if incluidas:
                partes.append(self.env._("incluiu %s", ", ".join(incluidas.mapped("name"))))
            if tiradas:
                partes.append(self.env._("tirou %s", ", ".join(tiradas.mapped("name"))))
            link.message_post(body=self.env._(
                "Unidades do link: %(quem)s %(mudou)s em %(quando)s. O endereço continua o mesmo; "
                "a página já vale com as unidades novas (agora: %(agora)s).",
                quem=quem.name, mudou=" e ".join(partes),
                quando=link._gz_data_local(fields.Datetime.now()),
                agora=", ".join(link.company_ids.mapped("name"))))

    # ── aviso de vencimento (onda c1, M11) ──────────────────────────────
    @api.model
    def _cron_aviso_vencimento(self, limite=AVISO_VENCIMENTO_POR_RODADA):
        """Rotina "Links dos termos: aviso de vencimento", diária.

        Link ativo, com endereço, que vence nos próximos 7 dias e ainda não foi avisado nesta
        validade: atividade a quem gerou o endereço. No máximo `limite` links por rodada (os mais
        perto de vencer primeiro; o resto sai na rodada seguinte, porque o domínio continua casando)
        e cada link isolado por savepoint."""
        agora = fields.Datetime.now()
        links = self.sudo().search([
            ("active", "=", True), ("gerado_em", "!=", False), ("expira_em", ">", agora),
            ("expira_em", "<=", agora + timedelta(days=AVISO_VENCIMENTO_DIAS)),
            ("vencimento_avisado_em", "=", False)], order="expira_em, id", limit=limite)
        feitos = 0
        for link in links:
            try:
                with self.env.cr.savepoint():
                    link._gz_avisar_vencimento()
                    feitos += 1
            except Exception:  # noqa: BLE001 — isolado pelo savepoint; volta na próxima rodada
                _logger.exception("Termos assinados: o aviso de vencimento do link %s falhou",
                                  link.id)
        return feitos

    def _gz_avisar_vencimento(self):
        """A atividade "O link de <nome> vence em dd/mm — Prorrogar" a quem gerou o endereço (sem
        ele, ou inativo, o administrador) e o carimbo do aviso."""
        self.ensure_one()
        link = self.sudo()
        usuario = link.gerado_por
        if not (usuario.active and usuario._is_internal()):
            usuario = self.env.ref("base.user_admin")
        vence = pytz.utc.localize(link.expira_em).astimezone(link._gz_fuso_link())
        link.activity_schedule(
            "gz_contratos_clinica.atividade_link_vence", date_deadline=vence.date(),
            user_id=usuario.id,
            summary=self.env._("O link de %(nome)s vence em %(dia)s — Prorrogar",
                               nome=link.name, dia=vence.strftime("%d/%m")),
            note=self.env._(
                "O link dos termos assinados de %(nome)s (unidades: %(unidades)s) para de abrir "
                "em %(dia)s às %(hora)s. Se a pessoa ainda precisa da página, abra o link e use "
                "Prorrogar 90 dias: o endereço continua o mesmo. Se não precisa mais, Revogar.",
                nome=link.name, unidades=", ".join(link.company_ids.mapped("name")),
                dia=vence.strftime("%d/%m/%Y"), hora=vence.strftime("%H:%M")))
        link.vencimento_avisado_em = fields.Datetime.now()
        return True

    def _gz_vencimento_fechar_aviso(self):
        """Depois de mudar a validade ou revogar: a atividade de vencimento sai da lista —
        concluída quando o link passou a valer além dos 7 dias; apagada quando foi revogado."""
        limite = fields.Datetime.now() + timedelta(days=AVISO_VENCIMENTO_DIAS)
        tipo = ["gz_contratos_clinica.atividade_link_vence"]
        for link in self.sudo():
            if not link.active:
                link.activity_unlink(tipo)
            elif link.expira_em and link.expira_em > limite:
                link.activity_feedback(tipo, feedback=self.env._(
                    "Validade nova: até %s.", link._gz_data_local(link.expira_em, "%d/%m/%Y")))

    def unlink(self):
        # Acesso antes da contagem em `sudo` (varredura de 16/10/2026): sem isto, quem não pode
        # excluir descobria pela mensagem se o link de outra unidade já tinha sido usado.
        self.check_access("unlink")
        usados = self.env["gz.termo.link.log"].sudo().search_count(
            [("link_id", "in", self.ids)], limit=1)
        if usados:
            raise UserError(self.env._(
                "Link com acesso registrado não se exclui: revogue-o. O registro de acesso "
                "precisa continuar dizendo de quem era o link."))
        return super().unlink()

    # ── botões da tela do gestor ────────────────────────────────────────
    def action_gerar(self):
        """Gera (ou troca) o endereço e o mostra UMA vez.

        O endereço vai no contexto da ação (`default_url`) para o assistente, que fecha sem
        salvar: o token em claro não é gravado nem na tabela transitória. Trocar mata o anterior
        na hora (a impressão muda, e a sessão aberta com ele também cai). Revogado ou vencido
        voltam a valer com o endereço NOVO (vencido ganha 90 dias).
        """
        self.ensure_one()
        self.check_access("write")
        usuario = self.env.user
        token = secrets.token_urlsafe(32)
        agora = fields.Datetime.now()
        vals = {"token_hash": gz_hash_token(token), "token_dica": token[-4:],
                "gerado_em": agora, "gerado_por": usuario.id}
        if not self.active:
            vals.update(active=True, revogado_em=False, revogado_por=False)
        if not self.expira_em or self.expira_em <= agora:
            vals["expira_em"] = agora + timedelta(days=VALIDADE_PADRAO_DIAS)
        anterior = self.sudo().token_hash
        self.sudo().with_context(gz_termo_link_interno=MARCA).write(vals)
        self.message_post(body=self.env._(
            "Endereço novo gerado por %(quem)s (final …%(dica)s). %(antes)s",
            quem=usuario.name, dica=vals["token_dica"],
            antes=self.env._("O endereço anterior parou de funcionar.") if anterior else ""))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Copie o link agora"),
            "res_model": "gz.termo.link.mostrar",
            "view_mode": "form",
            "views": [(self.env.ref("gz_contratos_clinica.gz_termo_link_mostrar_view_form").id,
                       "form")],
            "target": "new",
            "context": {"default_link_id": self.id, "default_url": self._gz_url(token)},
        }

    def action_prorrogar(self):
        """+90 dias, mesmo endereço; teto de 365 dias a partir de hoje."""
        agora = fields.Datetime.now()
        teto = agora + timedelta(days=VALIDADE_MAXIMA_DIAS)
        for link in self:
            link.check_access("write")
            if not link.active:
                raise UserError(self.env._(
                    "O link de %(nome)s foi revogado e não se prorroga. Use \"Gerar novo link\".",
                    nome=link.name))
            base = max(link.expira_em or agora, agora)
            link.expira_em = min(base + timedelta(days=VALIDADE_PADRAO_DIAS), teto)
            link.message_post(body=self.env._(
                "Prorrogado até %(data)s por %(quem)s (o endereço continua o mesmo).",
                data=link._gz_data_local(link.expira_em, "%d/%m/%Y"), quem=self.env.user.name))
        return True

    def action_revogar(self):
        """Arquiva: para de abrir na próxima requisição, inclusive com a página aberta."""
        self.check_access("write")
        agora = fields.Datetime.now()
        for link in self.filtered("active"):
            link.with_context(gz_termo_link_interno=MARCA).write({
                "active": False, "revogado_em": agora, "revogado_por": self.env.uid})
            link.message_post(body=self.env._(
                "Revogado por %(quem)s. O endereço não abre mais.", quem=self.env.user.name))
        return True

    def _gz_acao_registro(self, acoes, nome):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": nome,
            "res_model": "gz.termo.link.log", "view_mode": "list",
            "domain": [("link_id", "=", self.id), ("acao", "in", acoes)],
            "context": {"create": False},
        }

    def action_ver_acessos(self):
        return self._gz_acao_registro(
            [chave for chave, _rotulo in ACOES_LOG],
            self.env._("Registro de acesso — %(nome)s", nome=self.name))

    def action_ver_downloads(self):
        return self._gz_acao_registro(
            ["baixou"], self.env._("Downloads — %(nome)s", nome=self.name))

    # ── contrato com o controller (decisao_admin §2.6) ──────────────────
    @api.model
    def _gz_por_token(self, token):
        """O link VÁLIDO deste token (ativo e no prazo), ou vazio. Busca pela impressão."""
        if not token or not isinstance(token, str) or len(token) > 128:
            return self.browse()
        impressao = gz_hash_token(token)
        link = self.sudo().search([
            ("token_hash", "=", impressao), ("active", "=", True),
            ("expira_em", ">", fields.Datetime.now())], limit=1)
        # Igualdade no banco já não vaza tempo útil (quem tenta não controla a impressão); a
        # comparação em tempo constante é defesa em profundidade, de custo zero.
        if link and hmac.compare_digest(link.token_hash or "", impressao):
            return link
        return self.browse()

    @api.model
    def _gz_por_impressao_qualquer(self, token):
        """Revogado ou vencido também: só para o registro da recusa dizer DE QUAL link foi."""
        if not token or not isinstance(token, str) or len(token) > 128:
            return self.browse()
        return self.sudo().with_context(active_test=False).search(
            [("token_hash", "=", gz_hash_token(token))], limit=1)

    def _gz_valido(self):
        self.ensure_one()
        link = self.sudo()
        return bool(link.active and link.token_hash and link.expira_em
                    and link.expira_em > fields.Datetime.now())

    def _gz_url(self, token):
        self.ensure_one()
        return "%s/gz/termos/%s" % (self.get_base_url().rstrip("/"), token)

    # ── FD2b: a assinatura da linha no formulário das notas ─────────────
    @staticmethod
    def _gz_agora_epoch():
        return calendar.timegm(fields.Datetime.now().utctimetuple())

    def _gz_hmac_linha(self, ref, carimbo):
        link = self.sudo()
        return hmac_do_servidor(link.env, ESCOPO_ASSINATURA_LINHA,
                                (link.id, link.token_hash or "", ref, carimbo))

    def _gz_assinar_linha(self, ref, carimbo=None):
        """A assinatura ("<carimbo>.<hmac>") que o formulário do painel de uma linha PARADA leva
        (FD2b): HMAC do servidor sobre (id do link, impressão ATUAL do link, `ref`, carimbo). Gravar
        uma anotação exige a assinatura daquela linha — é ela que deixa gravar no caso que andou e
        saiu da lista sem abrir a gravação a qualquer id das unidades (nem um "existe/não existe")."""
        self.ensure_one()
        carimbo = int(self._gz_agora_epoch() if carimbo is None else carimbo)
        return "%s.%s" % (carimbo, self._gz_hmac_linha(ref, carimbo))

    def _gz_assinatura_valida(self, ref, assinatura):
        """A assinatura é deste link (com o endereço de AGORA: gerar outro endereço invalida as
        antigas), desta `ref` e de até 24 h atrás (`ASSINATURA_LINHA_SEGUNDOS`)."""
        self.ensure_one()
        if not isinstance(ref, str) or not isinstance(assinatura, str) or len(assinatura) > 128:
            return False
        carimbo, _ponto, valor = assinatura.partition(".")
        # FD2c (D3-2): o formato ANTES do `consteq` (que recusa `str` não ASCII com TypeError → 500).
        if not (carimbo.isascii() and carimbo.isdigit() and 0 < len(carimbo) <= 12
                and _HMAC_HEX.fullmatch(valor)):
            return False
        agora, carimbo = self._gz_agora_epoch(), int(carimbo)
        if not agora - ASSINATURA_LINHA_SEGUNDOS <= carimbo <= agora + ASSINATURA_LINHA_FOLGA:
            return False
        if not self.sudo().token_hash:
            return False
        return consteq(self._gz_hmac_linha(ref, carimbo), valor)

    # ── unidades do link (PAR2) ─────────────────────────────────────────
    def _gz_unidades(self):
        """As unidades do link, na ordem das empresas (sequência, nome)."""
        self.ensure_one()
        return self.sudo().company_ids

    def _gz_ids_unidades(self, unidade=None):
        """Os ids das unidades que uma consulta deste link pode ver: todas as do link; com
        `unidade` (a do seletor), só ela — se for do link. Unidade de fora não vira "todas": vira
        NENHUMA. O conjunto nunca passa do link."""
        proprias = self._gz_unidades().ids
        if not unidade:
            return proprias
        return [empresa for empresa in unidade.ids if empresa in proprias]

    @api.model
    def _gz_rotulo_unidade(self, empresa):
        """Como a unidade aparece na página (coluna e seletor "Unidade"). Sem o autoatendimento, o
        nome da empresa; ele troca pelo nome público da unidade."""
        return empresa.name or ""

    def _gz_fuso_link(self):
        """O fuso do link: o da primeira unidade (período, "hoje", validade). A data de cada linha
        sai no fuso da unidade DELA (`_gz_data_local(..., empresa=)`)."""
        self.ensure_one()
        return self._gz_unidades()[:1]._gz_fuso()

    def _gz_data_local(self, momento, formato="%d/%m/%Y %H:%M", empresa=None):
        """Data e hora no fuso da unidade (a página não tem usuário com fuso): a de `empresa`, ou
        a do link."""
        self.ensure_one()
        if not momento:
            return ""
        fuso = empresa._gz_fuso() if empresa else self._gz_fuso_link()
        return pytz.utc.localize(momento).astimezone(fuso).strftime(formato)

    def _gz_inicio_do_dia_utc(self, dia):
        self.ensure_one()
        fuso = self._gz_fuso_link()
        return fuso.localize(datetime.combine(dia, time.min)).astimezone(pytz.utc).replace(
            tzinfo=None)

    def _gz_dominio_termos(self, busca=None, de=None, ate=None, unidade=None):
        """Os termos que ESTE link enxerga: assinados, dos quatro tipos, com PDF final, de uma
        das unidades do link pela unidade do convênio (ou pela empresa do termo quando o convênio
        vale em todas).

        `de`/`ate`: datas (`date`) no fuso do link, inclusivas. `busca`: texto da caixa
        (`gz.contrato._gz_termos_pagina_busca`). `unidade`: a do seletor (`_gz_ids_unidades`).
        Sempre avaliado em `sudo` pelo chamador — nunca com as empresas da sessão.
        """
        self.ensure_one()
        empresas = self._gz_ids_unidades(unidade)
        dominio = [
            ("estado", "=", "assinado"),
            ("tipo_id.efeito", "in", EFEITOS_PAGINA),
            # FR9: o termo assinado em papel (com o papel anexado) também entra.
            "|", ("request_id.documento_assinado_hash", "!=", False),
            "&", ("assinatura_meio", "=", "papel"), ("papel_documento", "!=", False),
            "|", ("vinculo_id.convenio_id.convenio_company_id", "in", empresas),
            "&", ("vinculo_id.convenio_id.convenio_company_id", "=", False),
            ("company_id", "in", empresas),
        ]
        if de:
            dominio.append(("data_assinatura", ">=", self._gz_inicio_do_dia_utc(de)))
        if ate:
            dominio.append(("data_assinatura", "<",
                            self._gz_inicio_do_dia_utc(ate + timedelta(days=1))))
        if busca:
            dominio += self.env["gz.contrato"]._gz_termos_pagina_busca(busca)
        return dominio

    def _gz_avisar_limite(self, notas=False):
        """Teto de downloads atingido: UMA atividade por dia a quem gerou o endereço.

        Raspagem em massa é o sinal típico de link vazado; sem suspensão automática (o dono quer
        simples): quem gerou decide se revoga. `notas` (FD1): o teto próprio das aberturas do
        painel "Notas e histórico" (300 por hora) — outra atividade, com o texto dele.
        """
        self.ensure_one()
        link = self.sudo()
        tipo = self.env.ref("mail.mail_activity_data_todo")
        if notas:
            resumo = self.env._("Link dos termos: acima do limite de consultas às notas")
            nota = self.env._(
                "O link de %(nome)s (unidades: %(unidade)s) abriu as notas e o histórico dos "
                "contratos parados mais de %(teto)s vezes em uma hora e foi recusado até a hora "
                "seguinte. Se não foi a própria pessoa trabalhando a fila, revogue o link.",
                nome=link.name, unidade=", ".join(link.company_ids.mapped("name")),
                teto=NOTAS_POR_HORA)
        else:
            resumo = self.env._("Link dos termos: acima do limite de downloads")
            nota = None
        ja = self.env["mail.activity"].sudo().with_context(active_test=False).search_count([
            ("res_model", "=", self._name), ("res_id", "=", link.id),
            ("activity_type_id", "=", tipo.id), ("summary", "=", resumo),
            ("create_date", ">=", self.env.cr.now() - timedelta(days=1))], limit=1)
        if ja:
            return False
        usuario = link.gerado_por
        if not (usuario.active and usuario._is_internal()):
            usuario = self.env.ref("base.user_admin")
        link.activity_schedule(
            "mail.mail_activity_data_todo", user_id=usuario.id, summary=resumo,
            note=nota or self.env._(
                "O link de %(nome)s (unidades: %(unidade)s) passou de %(teto)s ações em uma hora "
                "(downloads, reenvios, WhatsApp, anotações e recusas) e foi recusado até a hora "
                "seguinte. Se não foi a própria pessoa, revogue o link e veja no registro de acesso "
                "o que foi baixado.",
                nome=link.name, unidade=", ".join(link.company_ids.mapped("name")),
                teto=DOWNLOADS_POR_HORA))
        return True

    # ── Aba "Contratos parados" (PAR1, 17/10/2026): ponto de extensão ───
    # A página mora aqui, mas o pedido parado é do autoatendimento (`gz_clinica_adesao`, que
    # depende deste módulo e estende estes métodos em `models/pagina_parados.py`). Sem ele, a aba
    # não existe e as rotas novas respondem a página neutra (404). O controller só chama estes
    # métodos DEPOIS de validar o link da sessão; cada um avalia em `sudo`, sempre pelas unidades
    # do link (PAR2: o conjunto; `unidade`, a do seletor) — nunca pelas empresas da sessão.
    def _gz_parados_disponivel(self):
        """A aba "Contratos parados" existe para este link? Sem o autoatendimento, não."""
        return False

    def _gz_parados_pagina(self, busca=None, de=None, ate=None, pagina=1, por_pagina=50,
                           unidade=None, estagio=None):
        """A aba dos parados: {"linhas": [dict], "total": int, "tem_mais": bool, "cpf": bool}.

        Cada linha (só o que a tela mostra — sem CPF, telefone, e-mail, foto ou UC): "id",
        "entrada", "unidade" (o rótulo da unidade do pedido), "titular", "pedido", "tipo",
        "dependentes", "mais", "movimentacao", "situacao", "situacao_rotulo", "reenviar"
        ({"pode", "motivo"}), "whatsapp" ({"pode", "motivo"}), "optout". `de`/`ate` são datas
        locais (data de entrada); `unidade`: a do seletor (`_gz_ids_unidades`); `por_pagina=0`:
        só o total (o contador da aba). "pagina": a página que valeu — além do fim, a ÚLTIMA (onda
        c1, Q2: o controller mostra "Mostrando…" por ela).

        FD1 (entrega 1710d, a lista como extensão do CRM): a linha pode ser um pedido ou um lead
        do CRM, e ganha "ref" (a referência tipada do painel das notas: "p<id>" ou "l<id>"),
        "lead" (bool; o lead não tem "Reenviar link": "sem_reenvio"), "lead_nome", "primeiro_nome",
        "estagio" ({"id", "nome", "cor", "dias", "detalhe"}: o selo da coluna "Situação") e
        "anotacoes" (o contador do ícone das notas). O resultado ganha "estagios" (a faixa do
        gargalo: [{"id", "nome", "cor", "total"}], na ordem do funil), "estagio" (o id do filtro que
        valeu, 0 = todos; valor que não é da faixa é ignorado) e "total_geral" (sem o filtro do
        estágio: o contador da aba)."""
        return {"linhas": [], "total": 0, "total_geral": 0, "tem_mais": False, "cpf": False,
                "pagina": 1, "estagios": [], "estagio": 0}

    def _gz_parados_reenviar(self, registro_id):
        """Reenvia ao cliente o link certo para a etapa do pedido parado `registro_id`.

        None: o pedido não é parado de uma unidade do link (o controller responde 404). Senão
        {"ok": bool, "mensagem": str, "registro": recordset, "empresa": a unidade do pedido} — o
        controller registra o ato no log só com "ok"."""
        return None

    def _gz_parados_whatsapp(self, registro_id):
        """O endereço do WhatsApp do cliente do pedido parado `registro_id`, com a mensagem da
        unidade DO PEDIDO: {"url": str, "registro": recordset, "empresa": a unidade do pedido};
        None quando não é parado de uma unidade do link ou não há número (o controller responde
        404)."""
        return None

    # ── FD1 (entrega 1710d): o painel "Notas e histórico" e o lead do CRM ──
    # `ref` é a referência tipada da linha, já conferida pelo controller (`^[pl][0-9]{1,9}$`):
    # "p<id>" (pedido) ou "l<id>" (lead do CRM). Quem sabe o que é cada uma é o autoatendimento.
    def _gz_parados_notas(self, ref):
        """O painel da linha `ref`: {"linha": a linha da lista (mesmas chaves de
        `_gz_parados_pagina`), "notas_crm": str (texto puro, já mascarado; "" sem notas),
        "historico": [{"quando", "quem", "tipo", "texto", "origem"}] (mais novo primeiro, texto
        puro já mascarado), "mais": int (quantos itens ficaram de fora, só no Odoo), "registro",
        "empresa", "referencia" (para o registro de acesso), "motivo_recusa": str (FD2: o motivo
        que o titular digitou ao recusar o termo, já mascarado; "" sem)}. None: a linha não é parada
        de uma unidade do link (o controller responde 404)."""
        return None

    def _gz_parados_anotar(self, ref, texto):
        """Grava `texto` como anotação interna (sem e-mail, sem notificar ninguém) no chatter da
        linha `ref`: {"ok": bool, "mensagem": str, "registro", "empresa", "referencia", "saiu":
        bool}. None: a linha não é de uma unidade do link (404). FD2: vale também para o registro
        das unidades do link que deixou de ser parado ("saiu": True — a página devolve o aviso e a
        caixa, sem o histórico). FD2b: a página só chama este gancho com a assinatura da linha
        válida (`_gz_assinatura_valida`) — emitida só no painel de uma linha parada."""
        return None

    def _gz_parados_whatsapp_lead(self, lead_id):
        """O WhatsApp do lead do CRM `lead_id` da aba dos parados, como o do pedido
        (`_gz_parados_whatsapp`): {"url", "registro", "empresa", "referencia"}; None quando não é
        lead parado de uma unidade do link ou não há celular (404)."""
        return None

    # ── FG1 (entrega 1910b): WhatsApp e Notas na aba dos ASSINADOS ──────
    # Pedido do dono (19/10/2026): "junto com o botão de 'baixar', preciso também de um botão de
    # WhatsApp e notas. Semelhante ao que temos na aba de 'Contratos parados'." A linha é o TERMO
    # (`_gz_dominio_termos`); a referência tipada do painel é "t<id>" (o controller confere o
    # formato). O número, o texto da unidade, o chatter e a higiene são do autoatendimento: sem ele,
    # nenhum botão (padrão {}) e as rotas novas dão a página neutra (padrão None).
    def _gz_termo_da_aba(self, contrato_id):
        """O termo `contrato_id` se a aba dos assinados DESTE link o mostra (o domínio de sempre,
        de todas as unidades do link — o seletor não entra); senão vazio. Em `sudo`."""
        self.ensure_one()
        Contrato = self.env["gz.contrato"].sudo().with_context(active_test=False)
        if not isinstance(contrato_id, int) or isinstance(contrato_id, bool):
            return Contrato
        return Contrato.search(self._gz_dominio_termos() + [("id", "=", contrato_id)], limit=1)

    def _gz_assinados_acoes(self, contratos):
        """Os botões WhatsApp e Notas dos termos `contratos` (os da página da aba dos assinados):
        {id do termo: {"ref": "t<id>", "primeiro_nome": str, "whatsapp": {"pode", "motivo"},
        "optout": bool, "anotacoes": int}} — só o que a tela mostra (nunca o número). Padrão {}:
        sem o autoatendimento, a coluna fica só com "Baixar PDF"."""
        return {}

    def _gz_assinados_whatsapp(self, contrato_id):
        """O WhatsApp do titular do termo `contrato_id` da aba dos assinados, com a mensagem da
        unidade do termo: {"url", "contrato", "registro", "empresa", "referencia"}; None quando o
        termo não é da aba deste link ou não há celular (o controller responde 404)."""
        return None

    def _gz_assinados_notas(self, ref):
        """O painel "Notas e histórico" do termo `ref` ("t<id>"): {"contrato": o termo,
        "notas_crm": str, "sem_crm": bool (termo sem pedido: não há CRM), "historico", "mais",
        "registro", "empresa", "referencia", "motivo_recusa"} — as chaves do painel dos parados,
        já em texto puro e mascarado; a LINHA é a da lista dos assinados (o controller). None: o
        termo não é da aba deste link (404)."""
        return None

    def _gz_assinados_anotar(self, ref, texto):
        """Grava `texto` como anotação interna (sem e-mail, sem notificar ninguém) no chatter do
        termo `ref` (ou do lead/pedido dele): {"ok", "mensagem", "contrato", "registro", "empresa",
        "referencia"}. None: o termo não é da aba deste link (404). A página só chama este gancho
        com a assinatura da linha válida (`_gz_assinatura_valida`, emitida no painel do termo)."""
        return None


class GzTermoLinkLog(models.Model):
    """Imutável no MODELO (o ACL não segura o administrador): `write` sempre recusa e `unlink` só
    passa no expurgo por retenção (contexto `gz_expurgo_retencao` com a sentinela do servidor,
    `gz_marcas.MARCA` — FH1) E para o que já venceu o prazo
    de guarda — a válvula não serve para apagar acesso recente. Padrão de
    `gz_clinica/models/gz_acesso_log.py`."""
    _name = "gz.termo.link.log"
    _description = "Registro de acesso aos termos assinados"
    _order = "id desc"
    _rec_name = "acao"

    link_id = fields.Many2one(
        "gz.termo.link", "Link", ondelete="set null", index=True,
        help="O link usado (vazio quando o token não existia).")
    company_id = fields.Many2one(
        "res.company", "Unidade", index=True,
        help="A unidade do ato: a do termo baixado, a do pedido do reenvio ou do WhatsApp, a "
             "escolhida no seletor da busca; nos atos do link inteiro (abrir, recusa, limite), a "
             "unidade do link quando ele tem uma só (com várias, fica em branco: o link diz "
             "quais).")
    acao = fields.Selection(
        ACOES_LOG, "O que aconteceu", required=True, index=True,
        help="O que aconteceu. O texto buscado e o token tentado nunca são gravados.")
    contrato_id = fields.Many2one(
        "gz.contrato", "Termo", ondelete="set null",
        help="O termo baixado.")
    # PAR1 (17/10/2026): o pedido parado sobre o qual foi o ato (reenviar o link, abrir o
    # WhatsApp). Referência genérica: a página não depende do autoatendimento, que é quem tem
    # pedido; o nº fica gravado em texto para o registro continuar legível se o pedido sair.
    res_model = fields.Char(
        "Modelo do registro", size=64,
        help="O modelo do registro do ato (ex.: o pedido do autoatendimento).")
    res_id = fields.Many2oneReference(
        "Registro", model_field="res_model",
        help="O registro do ato (o pedido parado).")
    referencia = fields.Char(
        "Referência", size=64,
        help="O registro do ato em texto legível: o nº do pedido (ex.: AUT/2026/00049) ou, desde a "
             "FD1, o lead do CRM (ex.: Lead 10731 · Contato do site).")
    ip = fields.Char(
        "IP", size=45,
        help="IP de quem acessou (remote_addr com proxy_mode).")
    user_agent = fields.Char(
        "Navegador", size=200,
        help="Navegador.")
    na_sessao = fields.Boolean(
        "Recusa dentro da sessão",
        help="A recusa veio de quem já estava com a página aberta (termo ou pedido fora do link, "
             "link revogado ou vencido no meio da sessão), não da entrada pelo endereço. Conta no "
             "teto da hora do link, não no bloqueio do IP: na clínica, todas as recepções saem "
             "pelo mesmo IP.")

    def write(self, vals):
        """Registro de acesso não se edita — nem pelo administrador, nem no expurgo."""
        raise UserError(self.env._(
            "O registro de acesso aos termos assinados não pode ser alterado."))

    @api.model
    def _gz_limite_retencao(self, acao, agora):
        if acao in RETENCAO_DIAS:
            return agora - timedelta(days=RETENCAO_DIAS[acao])
        return agora - relativedelta(months=RETENCAO_MESES.get(acao, 12))

    def unlink(self):
        """Nem se apaga, salvo o expurgo por retenção — e só o que passou do prazo."""
        if not gz_marca(self.env, "gz_expurgo_retencao"):
            raise UserError(self.env._(
                "O registro de acesso aos termos assinados não pode ser excluído."))
        agora = self.env.cr.now()
        for log in self:
            if log.create_date and log.create_date > self._gz_limite_retencao(log.acao, agora):
                raise UserError(self.env._(
                    "O registro de acesso aos termos assinados ainda está no prazo de guarda e "
                    "não pode ser excluído."))
        return super().unlink()

    # ── contrato com o controller (decisao_admin §2.6) ──────────────────
    @api.model
    def _gz_registrar(self, link, acao, contrato=None, registro=None, empresa=None,
                      na_sessao=False, referencia=None):
        """Grava um ato. IP por `remote_addr` (com `proxy_mode`, o Odoo já aplica o ProxyFix:
        `X-Forwarded-For` é forjável e não entra). O token e o texto buscado nunca entram (nem o
        texto da anotação, FD1: ele fica no chatter).

        `registro`: o pedido parado do ato (PAR1) — modelo, id e o nº (`display_name`); desde a
        FD1, também o lead do CRM, com a `referencia` legível que o gancho der.
        `empresa` (PAR2): a unidade do ato; sem ela, a do termo, ou a do link quando é uma só.
        `na_sessao` (onda c1): a recusa veio de dentro de uma sessão aberta — não conta no
        bloqueio do IP (`_gz_ip_bloqueado`)."""
        ip = agente = ""
        if request:
            ip = request.httprequest.remote_addr or ""
            agente = (request.httprequest.headers.get("User-Agent") or "")[:200]
        link = link.sudo() if link else self.env["gz.termo.link"]
        registro = registro.sudo() if registro else None
        if not empresa and contrato:
            empresa = contrato._gz_termos_pagina_unidade()
        if not empresa and len(link.company_ids) == 1:
            empresa = link.company_ids
        return self.sudo().create({
            "link_id": link.id or False,
            "company_id": empresa.id if empresa else False,
            "acao": acao,
            "contrato_id": contrato.id if contrato else False,
            "res_model": registro._name if registro else False,
            "res_id": registro.id if registro else False,
            "referencia": (referencia or registro.display_name or "")[:64] if registro else False,
            "ip": ip[:45],
            "user_agent": agente,
            "na_sessao": bool(na_sessao),
        })

    @api.model
    def _gz_ip_bloqueado(self, ip):
        """10 recusas do IP na ENTRADA em 15 min. Contagem no BANCO (vários workers); `cr.now()`
        porque é o relógio do `create_date`. As recusas de dentro de uma sessão (`na_sessao`) não
        contam (onda c1): quem já entrou com um link válido não está adivinhando endereço — e na
        clínica todas as recepções saem pelo mesmo IP."""
        return self.sudo().search_count([
            ("acao", "=", "negado"), ("ip", "=", ip or ""), ("na_sessao", "=", False),
            ("create_date", ">=", self.env.cr.now() - JANELA_RECUSAS)],
            limit=RECUSAS_POR_IP) >= RECUSAS_POR_IP

    @api.model
    def _gz_downloads_na_hora(self, link):
        return self.sudo().search_count([
            ("link_id", "=", link.id), ("acao", "=", "baixou"),
            ("create_date", ">=", self.env.cr.now() - timedelta(hours=1))],
            limit=DOWNLOADS_POR_HORA)

    @api.model
    def _gz_atos_na_hora(self, link):
        """Downloads, reenvios, cliques no WhatsApp, anotações e recusas deste link na última hora
        (PAR1; recusas desde a PAR2; anotações desde a FD1): o teto da hora é um só para tudo o que
        tira dado, manda mensagem, grava no Odoo ou tenta um id fora do link."""
        return self.sudo().search_count([
            ("link_id", "=", link.id), ("acao", "in", ATOS_COM_TETO),
            ("create_date", ">=", self.env.cr.now() - timedelta(hours=1))],
            limit=DOWNLOADS_POR_HORA)

    @api.model
    def _gz_notas_na_hora(self, link):
        """Quantas vezes este link abriu o painel "Notas e histórico" na última hora (FD1): o teto
        próprio dele (`NOTAS_POR_HORA`), fora do teto das ações."""
        return self.sudo().search_count([
            ("link_id", "=", link.id), ("acao", "=", "viu_notas"),
            ("create_date", ">=", self.env.cr.now() - timedelta(hours=1))],
            limit=NOTAS_POR_HORA)

    @api.model
    def _gz_limites_na_hora(self, link):
        """Quantos "Acima do limite" deste link já foram registrados na última hora (PAR2, P2)."""
        return self.sudo().search_count([
            ("link_id", "=", link.id), ("acao", "=", "limite"),
            ("create_date", ">=", self.env.cr.now() - timedelta(hours=1))],
            limit=LIMITES_REGISTRADOS_POR_HORA)

    @api.model
    def _cron_expurgo(self, limite=5000):
        """Retenção: lista/busca/download 12 meses; recusa e limite 30 dias. Teto por rodada e
        savepoint por grupo (o que sobrar sai na rodada seguinte)."""
        agora = self.env.cr.now()
        grupos = [(acao, self._gz_limite_retencao(acao, agora))
                  for acao in list(RETENCAO_MESES) + list(RETENCAO_DIAS)]
        removidos = 0
        for acao, corte in grupos:
            vencidos = self.sudo().search(
                [("acao", "=", acao), ("create_date", "<", corte)], limit=limite, order="id")
            if not vencidos:
                continue
            try:
                with self.env.cr.savepoint():
                    vencidos.with_context(gz_expurgo_retencao=MARCA).unlink()
                removidos += len(vencidos)
            except Exception:  # noqa: BLE001 — um grupo com problema não para os demais
                _logger.exception("Termos assinados: expurgo de '%s' falhou", acao)
        if removidos:
            _logger.info("Termos assinados: %s registro(s) de acesso expurgado(s)", removidos)
        return removidos


class GzTermoLinkMostrar(models.TransientModel):
    _name = "gz.termo.link.mostrar"
    _description = "Endereço do link dos termos (mostrado uma vez)"

    link_id = fields.Many2one(
        "gz.termo.link", "Link", ondelete="cascade",
        help="O link cujo endereço acabou de ser gerado.")
    url = fields.Char(
        "Endereço", readonly=True,
        help="Copie agora: este endereço não aparece de novo.")

    def action_copiei(self):
        """Apaga o assistente: a URL (com o token em claro) não fica na base."""
        self.unlink()
        return {"type": "ir.actions.act_window_close"}


class GzContratoPaginaTermos(models.Model):
    """Ganchos da página no termo (decisao_admin §2.6). O autoatendimento (`gz_clinica_adesao`,
    `termo_hooks.py`) estende os dois com o nº AUT e a situação do pedido."""
    _inherit = "gz.contrato"

    def _gz_termos_pagina_unidade(self):
        """A unidade do termo na página (PAR2): a do convênio; convênio "válido em todas", a
        empresa do termo — a mesma regra de `gz.termo.link._gz_dominio_termos`."""
        self.ensure_one()
        termo = self.sudo()
        return termo.vinculo_id.convenio_id.convenio_company_id or termo.company_id

    def _gz_termos_pagina_info(self):
        """{contrato_id: {"pedido": str|False, "situacao": "conferencia"|"aprovado"|"nao_aprovado"}}.

        Padrão sem autoatendimento: efeito executado = aprovado; senão, em conferência. 19/11: o
        termo SEM efeito (ex.: os do sistema antigo, FR14) assinado também é aprovado — não há o
        que executar, e "em conferência" nunca mudaria."""
        return {contrato.id: {
            "pedido": False,
            "situacao": "aprovado" if contrato.efeito_estado == "executado" or (
                contrato.efeito_estado == "nao_aplica" and contrato.estado == "assinado")
            else "conferencia",
        } for contrato in self}

    @api.model
    def _gz_termos_pagina_busca(self, texto):
        """Domínio da caixa de busca: nº do termo; nome do titular ou do dependente (3+ letras);
        CPF COMPLETO (11 dígitos), exato, do titular ou do dependente.

        CPF pela metade não casa com nada: a página não mostra CPF, e busca parcial a tornaria um
        oráculo de "este CPF é associado?". O CPF vem formatado (`000.000.000-00`, como o l10n_br
        grava) ou só com dígitos — os dois são procurados.
        """
        texto = (texto or "").strip()[:100]
        if not texto:
            return []
        partes = [[("name", "ilike", texto)]]
        digitos = _so_digitos(texto)
        if len(digitos) == 11 and re.fullmatch(r"[\d.\-\s/]+", texto):
            formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9],
                                                 digitos[9:])]
            partes += [[("vinculo_id.paciente_id.vat", "in", formas)],
                       [("dependente_vinculo_ids.paciente_id.vat", "in", formas)]]
        elif sum(1 for letra in texto if letra.isalpha()) >= 3:
            partes += [[("vinculo_id.paciente_id.name", "ilike", texto)],
                       [("dependente_vinculo_ids.paciente_id.name", "ilike", texto)]]
        return ["|"] * (len(partes) - 1) + [termo for parte in partes for termo in parte]

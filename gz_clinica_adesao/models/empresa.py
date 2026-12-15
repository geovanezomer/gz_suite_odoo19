# -*- coding: utf-8 -*-
"""Quem cuida do autoatendimento em cada unidade (27/09/2026).

Na EMPRESA, e não no convênio: cada unidade tem os seus responsáveis, e o
campo fica reaproveitável. Aparece nas Configurações da Clínica (que já são
por empresa: escolhe-se a unidade no topo).

Responsáveis são USUÁRIOS, e não contatos quaisquer: a atividade do Odoo
só se atribui a usuário. O WhatsApp sai do celular do contato do usuário.

Upgrade do autoatendimento (AD1M, 15/10/2026; decisao_admin §2.4, §2.6, decisão 8): a unidade
diz como aparece para o associado (`_gz_adesao_nome_unidade`), qual é a recepção DELA
(`_gz_adesao_recepcao`: nunca o número de outra unidade — A8) e em que horário local saem as
mensagens automáticas (`_gz_adesao_fora_da_janela`). Os textos por momento e o rodapé moram em
`mensagens.py`.

Auditoria funcional de 17/10/2026 (onda c1, FC2): o WhatsApp à EQUIPE sai só no expediente do
calendário da unidade (`_gz_adesao_fora_do_expediente`, M8); quem é da conferência e é responsável
de uma unidade tem de ter a unidade nas Empresas permitidas (A4, a regra mora em `conferencia.py`).
"""
import re
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError

#: até quantos dias à frente se procura o expediente da unidade para o WhatsApp à equipe (M8);
#: sem expediente nesse período (calendário vazio ou de férias coletivas), vale só a janela
EXPEDIENTE_DIAS = 14


def numero_brasil(valor):
    """(exibição, dígitos nacionais) de um telefone digitado: "(48) 99999-0000" e "48999990000".

    Tira o 55 do país. Com 10 ou 11 dígitos, formata; outro tamanho volta como foi digitado.
    Vazio (ou sem dígito): ("", "")."""
    digitos = re.sub(r"\D", "", valor or "")
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    if len(digitos) == 11:
        return "(%s) %s-%s" % (digitos[:2], digitos[2:7], digitos[7:]), digitos
    if len(digitos) == 10:
        return "(%s) %s-%s" % (digitos[:2], digitos[2:6], digitos[6:]), digitos
    if digitos:
        return (valor or "").strip(), digitos
    return "", ""


def escolher_numero(*candidatos):
    """O primeiro candidato com algum dígito: (exibição, dígitos, posição) — posição -1 sem nenhum.

    A ordem é a da decisão 8: WhatsApp da recepção → WhatsApp de suporte DESTA unidade →
    telefone DESTA unidade. Quem chama passa só valores da mesma unidade."""
    for posicao, candidato in enumerate(candidatos):
        numero, digitos = numero_brasil(candidato)
        if digitos:
            return numero, digitos, posicao
    return "", "", -1


#: FR13 (24/10/2026): o prazo para conferir fica entre 1 hora e 720 horas (30 dias de 24 h). Um valor
#: gigante (999999999 em produção) estourava a conta do prazo (`plan_hours` desiste depois de 1400
#: dias e o "prazo corrido" estoura o `datetime`): o prazo do pedido não era gravado de novo e o
#: "vencido" ficava com o carimbo antigo. Fora do intervalo (dado antigo), vale o limite mais perto.
PRAZO_HORAS_MIN = 1.0
PRAZO_HORAS_MAX = 720.0
PRAZO_HORAS_PADRAO = 2.0


class ResCompanyAutoatendimento(models.Model):
    _inherit = "res.company"

    gz_adesao_responsavel_ids = fields.Many2many(
        "res.users", "gz_adesao_resp_company_rel", "company_id", "user_id",
        string="Responsáveis pelo autoatendimento",
        help="Recebem a atividade, a notificação e o WhatsApp de cada inclusão "
             "a conferir. Em branco: o Administrador. Quem é da Conferência da unidade precisa "
             "ter esta unidade em Empresas permitidas (para cobrir outra unidade, marque-a no "
             "usuário antes).")
    gz_adesao_email_ids = fields.Many2many(
        "res.partner", "gz_adesao_email_company_rel", "company_id", "partner_id",
        string="Avisar por e-mail",
        help="Recebem um e-mail a cada solicitação enviada, e outro quando uma "
             "conferência passa do prazo.")
    gz_adesao_prazo_horas = fields.Float(
        "Prazo para conferir (horas)", default=2.0,
        help="Passado o prazo, o sistema avisa de novo os responsáveis e manda "
             "e-mail. Toda demora nesta etapa é prejuízo. De 1 a 720 horas (com \"Contar só "
             "horário comercial\", são horas de expediente). Ao mudar, o prazo dos pedidos na "
             "conferência é refeito com o valor novo (sem mandar aviso).")

    @api.constrains("gz_adesao_prazo_horas")
    def _check_gz_adesao_prazo_horas(self):
        for empresa in self:
            horas = empresa.gz_adesao_prazo_horas
            if not PRAZO_HORAS_MIN <= (horas or 0.0) <= PRAZO_HORAS_MAX:
                raise ValidationError(self.env._(
                    "O prazo para conferir deve ficar entre %(a)s e %(b)s horas (até 30 dias). "
                    "Exemplo: 4 = conferir em até 4 horas de expediente.",
                    a=int(PRAZO_HORAS_MIN), b=int(PRAZO_HORAS_MAX)))

    def _gz_adesao_prazo_horas_efetivo(self):
        """As horas do prazo que valem na conta: o valor da unidade dentro de 1–720 (o de fora,
        gravado antes da trava, vale o limite mais perto); vazio ou zero, o padrão (2 h)."""
        self.ensure_one()
        horas = self.sudo().gz_adesao_prazo_horas
        if not horas or horas <= 0:
            return PRAZO_HORAS_PADRAO
        return min(max(horas, PRAZO_HORAS_MIN), PRAZO_HORAS_MAX)

    def write(self, vals):
        refazer = {"gz_adesao_prazo_horas", "gz_adesao_horario_comercial"} & set(vals)
        resultado = super().write(vals)
        if refazer:
            self._gz_adesao_recalcular_prazos()
        return resultado

    def _gz_adesao_recalcular_prazos(self):
        """Refaz o prazo (`prazo_em`) dos pedidos ABERTOS na conferência destas unidades com o
        prazo ATUAL, a partir de "Na conferência desde" — sem aviso nem e-mail. O que volta a
        ficar dentro do prazo deixa de ser "atrasado" (e a rotina pode avisar de novo quando
        vencer pelo prazo novo). Devolve quantos pedidos mudaram."""
        Adesao = self.env["gz.clinica.adesao"].sudo()
        agora = fields.Datetime.now()
        mudou = 0
        for empresa in self:
            pedidos = Adesao.search([("company_id", "=", empresa.id), ("estado", "=", "pendente"),
                                     ("enviada_em", "!=", False)])
            for pedido in pedidos:
                prazo = pedido._gz_prazo(pedido.enviada_em)
                valores = {}
                if prazo != pedido.prazo_em:
                    valores["prazo_em"] = prazo
                if prazo > agora and (pedido.atrasada or pedido.escalada_em):
                    valores.update(atrasada=False, escalada_em=False)
                if valores:
                    pedido.write(valores)
                    mudou += 1
        return mudou
    gz_adesao_horario_comercial = fields.Boolean(
        "Contar só horário comercial", default=True,
        help="O prazo corre pelo calendário de trabalho da empresa: uma "
             "solicitação às 17h30 vence na manhã seguinte, e não à noite. E o WhatsApp "
             "à equipe só sai no expediente desse calendário (feriados cadastrados "
             "incluídos): no sábado, fica para segunda. O e-mail não muda.")

    gz_adesao_convite_dias = fields.Integer(
        "Link pessoal vale por (dias)", default=7,
        help="O link que abre direto no formulário dos dependentes. Vencido, "
             "a pessoa cai no fluxo normal (convênio, CPF e código).")
    gz_adesao_texto_convite = fields.Text(
        "Texto do convite",
        default="Oi, {nome}! Você pode incluir filhos, cônjuge e pais no seu "
                "convênio {convenio} por {valor_dependente} por mês cada, direto "
                "na conta de luz. Leva 2 minutos: {link_dependentes}",
        help="OBSOLETO desde 19.0.5.8.0: o texto agora fica em Mensagens ao associado (momento \"Convite para incluir dependentes\"). Era: enviado pelo botão "
             "\"Enviar link de inclusão\" na ficha.")
    gz_adesao_texto_recuperacao = fields.Text(
        "Texto para quem parou no meio",
        default="{nome}, falta pouco para incluir seus dependentes no {convenio}! "
                "Continue de onde parou: {link_dependentes}",
        help="OBSOLETO desde 19.0.5.8.0: o texto agora fica em Mensagens ao associado (momento \"Parou no meio (inclusão)\"). Era: enviado uma vez, 30 minutos "
             "depois de a pessoa confirmar o código e não enviar o formulário.")

    gz_adesao_texto_retomada_cadastro = fields.Text(
        "Texto para quem parou no meio do CADASTRO",
        default="{nome}, falta pouco para concluir o seu cadastro no convênio {convenio}! "
                "Continue de onde parou: {link}",
        help="OBSOLETO desde 19.0.5.8.0: o texto agora fica em Mensagens ao associado (momento \"Parou no meio (cadastro)\"). Era: enviado uma vez, 30 minutos "
             "depois de a pessoa confirmar o celular sem enviar o cadastro.")

    # ── Avisar por e-mail: a central (03/10/2026) ─────────────────────
    # Cada MOMENTO tem chave, template e (opcional) destinatários próprios;
    # sem destinatários próprios, vale a lista padrão (gz_adesao_email_ids).
    gz_adesao_m_enviada = fields.Boolean("E-mail: pedido enviado para conferência", default=True)
    gz_adesao_m_enviada_tpl = fields.Many2one(
        "mail.template", "Template (pedido enviado)",
        domain="[('model', '=', 'gz.clinica.adesao')]")
    gz_adesao_m_enviada_ids = fields.Many2many(
        "res.partner", "gz_adesao_m_enviada_rel", "company_id", "partner_id",
        string="Destinatários (pedido enviado)")
    gz_adesao_m_assinado = fields.Boolean("E-mail: termo assinado, com o PDF")
    gz_adesao_m_assinado_tpl = fields.Many2one(
        "mail.template", "Template (termo assinado)",
        domain="[('model', '=', 'gz.clinica.adesao')]")
    gz_adesao_m_assinado_ids = fields.Many2many(
        "res.partner", "gz_adesao_m_assinado_rel", "company_id", "partner_id",
        string="Destinatários (termo assinado)")
    gz_adesao_m_atrasada = fields.Boolean("E-mail: conferência atrasada", default=True)
    gz_adesao_m_atrasada_tpl = fields.Many2one(
        "mail.template", "Template (conferência atrasada)",
        domain="[('model', '=', 'gz.clinica.adesao')]")
    gz_adesao_m_atrasada_ids = fields.Many2many(
        "res.partner", "gz_adesao_m_atrasada_rel", "company_id", "partner_id",
        string="Destinatários (conferência atrasada)")

    #: momento -> template padrão (xmlid)
    _GZ_TEMPLATES_PADRAO = {
        "enviada": "gz_clinica_adesao.mail_template_aviso_enviada",
        "assinado": "gz_clinica_adesao.mail_template_aviso_assinado",
        "atrasada": "gz_clinica_adesao.mail_template_aviso_atrasada",
    }

    def _gz_adesao_momento(self, momento):
        """(ligado, template, e-mails) de um momento, nesta unidade."""
        self.ensure_one()
        ligado = self["gz_adesao_m_%s" % momento]
        template = self["gz_adesao_m_%s_tpl" % momento] or self.env.ref(
            self._GZ_TEMPLATES_PADRAO[momento], raise_if_not_found=False)
        parceiros = self["gz_adesao_m_%s_ids" % momento] or self.gz_adesao_email_ids
        return ligado, template, [p.email for p in parceiros if p.email]

    gz_adesao_whatsapp_suporte = fields.Char(
        "WhatsApp de suporte do autoatendimento",
        help="O botão \"Prefiro fazer com ajuda\" da primeira tela do autoatendimento (antes de "
             "a pessoa escolher o convênio) abre este WhatsApp; configurado numa unidade, vale "
             "para todas nessa tela. Escolhido o convênio, as telas mostram a recepção da "
             "unidade dele (este número só entra se a unidade não tiver o WhatsApp da "
             "recepção). Com DDD (ex.: 48 99999-0000).")

    # ── Upgrade do autoatendimento (fundação a0, 15/10/2026; decisao_admin §2.4) ──────────
    # Declarados aqui; o comportamento (recepção da unidade, rodapé, mensagens por momento,
    # janela, lembretes, resumo diário, vendedor dos leads) é das tarefas AD1M, AD2R e AD2C.
    gz_adesao_nome_unidade = fields.Char(
        "Nome da unidade para o associado",
        help="Como a unidade aparece para o associado no WhatsApp e nas telas (ex.: Convsul Morro "
             "da Fumaça). Em branco: o nome da empresa.")
    gz_adesao_whatsapp_recepcao = fields.Char(
        "WhatsApp da recepção",
        help="WhatsApp da recepção DESTA unidade, com DDD, para documentos e dúvidas. Vai no "
             "rodapé de toda mensagem do autoatendimento e nas telas. Em branco: o WhatsApp de "
             "suporte desta unidade; depois, o telefone da empresa. Nunca o de outra unidade.")
    gz_adesao_recepcao_horario = fields.Char(
        "Horário da recepção",
        help="Ex.: seg. a sex., 8h às 18h. Aparece entre parênteses ao lado do WhatsApp da "
             "recepção. Em branco, não aparece.")
    gz_adesao_janela_inicio = fields.Float(
        "Mensagens automáticas a partir de", default=8.0,
        help="Lembretes automáticos ao associado (e avisos à equipe pelo WhatsApp) só saem neste "
             "horário, na hora local da unidade. À equipe, também só no expediente do "
             "calendário (com \"Contar só horário comercial\"): no sábado, fica para segunda. "
             "As respostas a um ato (pedido recebido, termo assinado, aprovação, recusa) saem "
             "na hora.")
    gz_adesao_janela_fim = fields.Float(
        "Mensagens automáticas até", default=20.0,
        help="Lembretes automáticos ao associado (e avisos à equipe pelo WhatsApp) só saem neste "
             "horário, na hora local da unidade. À equipe, também só no expediente do "
             "calendário (com \"Contar só horário comercial\"): no sábado, fica para segunda. "
             "As respostas a um ato (pedido recebido, termo assinado, aprovação, recusa) saem "
             "na hora.")
    gz_adesao_lembrete_assinatura_horas = fields.Integer(
        "Lembrar de assinar a cada (horas)", default=24,
        help="Horas depois do envio, e entre um lembrete e outro, para lembrar o associado de "
             "assinar o termo. 0 desliga.")
    gz_adesao_lembretes_assinatura_max = fields.Integer(
        "Lembretes de assinatura (máximo)", default=3,
        help="Quantos lembretes de assinatura, no máximo, por pedido.")
    gz_adesao_docs_lembrete_horas = fields.Integer(
        "Lembrar dos documentos depois de (horas)", default=24,
        help="Horas sem os documentos (cadastro novo) até lembrar a pessoa com o link de envio. "
             "0 desliga.")
    gz_adesao_docs_lembretes_max = fields.Integer(
        "Lembretes de documentos (máximo)", default=2,
        help="Quantos lembretes de documentos, no máximo, por pedido.")
    gz_adesao_parado_dias = fields.Integer(
        "Termo parado há (dias)", default=3,
        help="Dias com o termo sem assinatura até a equipe ser avisada para ligar para a família. "
             "Nada é cancelado sozinho.")
    gz_adesao_resumo_ativo = fields.Boolean(
        "Resumo diário aos responsáveis", default=True,
        help="Todo dia útil, na hora abaixo, os responsáveis recebem por e-mail e WhatsApp o que "
             "está para aprovar, atrasado, parado ou sem entrega. Lista vazia: nada é enviado.")
    gz_adesao_resumo_hora = fields.Float(
        "Hora do resumo diário", default=8.0,
        help="Hora local do resumo diário.")
    gz_adesao_resumo_em = fields.Date(
        "Último resumo diário", readonly=True, copy=False,
        help="Dia do último resumo diário conferido (enviado ou sem nada a enviar).")
    gz_adesao_crm_user_id = fields.Many2one(
        "res.users", "Vendedor dos leads do autoatendimento",
        help="Vendedor dos leads do autoatendimento desta unidade. Em branco: sem vendedor, como "
             "hoje.")

    def _gz_adesao_link_suporte(self):
        """O link do botão "Prefiro fazer com ajuda" (02/10/2026) da tela da CIDADE (ainda sem
        unidade) e da página de link vencido. Depois de escolhido o convênio, nunca este:
        `_gz_adesao_recepcao` (A8; achado 5 da auditoria de 16/10/2026).

        Ordem: o número DESTA unidade; senão, o configurado em QUALQUER
        unidade (configurar numa só vale para todas — antes, o número posto
        na GPR não valia na FOR, e a página usava o fixo da FOR); só então o
        telefone de cadastro da empresa."""
        self.ensure_one()
        numero = self.gz_adesao_whatsapp_suporte or self.sudo().search(
            [("gz_adesao_whatsapp_suporte", "!=", False)], order="id", limit=1
        ).gz_adesao_whatsapp_suporte or self.phone or ""
        fone = "".join(c for c in numero if c.isdigit())
        if len(fone) in (10, 11):
            fone = "55" + fone
        if len(fone) < 12:
            return False
        return "https://wa.me/%s?text=%s" % (fone, "Ol%C3%A1%2C%20preciso%20de%20ajuda%20com%20o%20cadastro")

    def _gz_adesao_responsaveis(self):
        """Quem recebe as tarefas, avisos e o resumo da unidade. Obra 2811 (F2.2, ENG-4/ENG-B2):
        UMA regra na suíte — a do núcleo, `_gz_contato_responsaveis` (que este módulo estende em
        `contato_adesao.py`: os responsáveis ATIVOS e INTERNOS da unidade; sem eles, os gestores
        da unidade; sem nenhum, o administrador). Antes esta devolvia os responsáveis sem filtro (o inativo e o de portal recebiam
        a tarefa que ninguém via) e caía direto no administrador, por outro caminho."""
        self.ensure_one()
        return self._gz_contato_responsaveis()

    # ── A unidade para o associado (AD1M, 15/10/2026) ──────────────────
    def _gz_adesao_nome_unidade(self):
        """Como a unidade aparece no WhatsApp e nas telas; em branco, o nome da empresa."""
        self.ensure_one()
        return (self.gz_adesao_nome_unidade or "").strip() or self.name or ""

    def _gz_adesao_recepcao(self):
        """A recepção DESTA unidade: {"nome", "numero", "digitos", "wa_link", "horario"}.

        Número: WhatsApp da recepção → WhatsApp de suporte desta unidade → telefone desta
        unidade. Nunca o de outra (A8: `_gz_adesao_link_suporte` cai no de qualquer unidade, e
        continua assim só para o botão "Prefiro fazer com ajuda" da primeira tela, antes de
        haver unidade). Vale nas mensagens, nas telas do pedido e, desde o achado 5 da auditoria
        de 16/10/2026, na tela do código e em toda tela depois de escolhido o convênio.
        Sem número nenhum: "numero" e "digitos" vazios e "wa_link" False."""
        self.ensure_one()
        numero, digitos, _posicao = escolher_numero(
            self.gz_adesao_whatsapp_recepcao, self.gz_adesao_whatsapp_suporte, self.phone)
        return {
            "nome": self._gz_adesao_nome_unidade(),
            "numero": numero,
            "digitos": digitos,
            "wa_link": "https://wa.me/55%s" % digitos if len(digitos) in (10, 11) else False,
            "horario": (self.gz_adesao_recepcao_horario or "").strip().rstrip("."),
        }

    def _gz_adesao_fora_da_janela(self, agora=None):
        """False quando `agora` (UTC, sem fuso; padrão: agora) está na janela de mensagens
        automáticas da unidade, na hora LOCAL dela (`_gz_fuso`, nunca a do usuário); senão, o
        próximo início da janela, em UTC sem fuso — o valor de `proxima_em` da fila.

        Janela inválida (início ≥ fim, fora de 0–24): sem restrição."""
        self.ensure_one()
        agora = agora or fields.Datetime.now()
        inicio, fim = self.gz_adesao_janela_inicio or 0.0, self.gz_adesao_janela_fim or 0.0
        if not 0.0 <= inicio < fim <= 24.0:
            return False
        fuso = self._gz_fuso()
        local = pytz.utc.localize(agora).astimezone(fuso)
        hora = local.hour + local.minute / 60.0 + local.second / 3600.0
        if inicio <= hora < fim:
            return False
        dia = local.date() if hora < inicio else local.date() + timedelta(days=1)
        minutos = min(int(round(inicio * 60)), 23 * 60 + 59)
        proximo = fuso.localize(datetime.combine(dia, time(minutos // 60, minutos % 60)))
        return proximo.astimezone(pytz.utc).replace(tzinfo=None)

    def _gz_adesao_fora_do_expediente(self, agora=None):
        """O horário do WhatsApp À EQUIPE (`resp_*`; M8 da auditoria funcional de 17/10/2026: o
        aviso de trabalho saía no sábado e no domingo, porque a janela não tem dia útil).

        False quando `agora` (UTC sem fuso; padrão: agora) está ao mesmo tempo na janela de
        mensagens da unidade (`_gz_adesao_fora_da_janela`) e no expediente do calendário de
        trabalho dela (`resource_calendar_id`, feriados cadastrados descontados); senão, o
        primeiro instante que cumpre os dois, em UTC sem fuso — o `proxima_em` da fila.

        O calendário vale com "Contar só horário comercial" ligado, o mesmo interruptor do prazo
        para conferir (`gz.clinica.adesao._gz_prazo`); desligado, sem calendário ou sem expediente
        nos próximos `EXPEDIENTE_DIAS` dias: só a janela, como antes. O expediente é lido no fuso
        da UNIDADE (`_gz_fuso`), nunca no gravado no calendário (INTA4, A.2). As mensagens ao
        associado e o e-mail não passam por aqui."""
        self.ensure_one()
        agora = agora or fields.Datetime.now()
        calendario = self.resource_calendar_id
        if not (self.gz_adesao_horario_comercial and calendario):
            return self._gz_adesao_fora_da_janela(agora)
        inicio = pytz.utc.localize(agora)
        expediente = calendario._work_intervals_batch(
            inicio, inicio + timedelta(days=EXPEDIENTE_DIAS), tz=self._gz_fuso())[False]
        for comeco, fim, _presenca in expediente:
            quando = max(comeco.astimezone(pytz.utc).replace(tzinfo=None), agora)
            fim = fim.astimezone(pytz.utc).replace(tzinfo=None)
            while quando < fim:
                janela = self._gz_adesao_fora_da_janela(quando)
                if not janela:
                    return False if quando == agora else quando
                quando = janela
        return self._gz_adesao_fora_da_janela(agora)


class ResConfigSettingsAutoatendimento(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_responsavel_ids = fields.Many2many(
        related="company_id.gz_adesao_responsavel_ids", readonly=False)
    gz_adesao_email_ids = fields.Many2many(
        related="company_id.gz_adesao_email_ids", readonly=False)
    gz_adesao_prazo_horas = fields.Float(
        related="company_id.gz_adesao_prazo_horas", readonly=False)
    gz_adesao_horario_comercial = fields.Boolean(
        related="company_id.gz_adesao_horario_comercial", readonly=False)
    gz_adesao_convite_dias = fields.Integer(
        related="company_id.gz_adesao_convite_dias", readonly=False)
    gz_adesao_texto_convite = fields.Text(
        related="company_id.gz_adesao_texto_convite", readonly=False)
    gz_adesao_texto_recuperacao = fields.Text(
        related="company_id.gz_adesao_texto_recuperacao", readonly=False)
    gz_adesao_texto_retomada_cadastro = fields.Text(
        related="company_id.gz_adesao_texto_retomada_cadastro", readonly=False)
    gz_adesao_whatsapp_suporte = fields.Char(
        related="company_id.gz_adesao_whatsapp_suporte", readonly=False)
    gz_adesao_m_enviada = fields.Boolean(related="company_id.gz_adesao_m_enviada", readonly=False)
    gz_adesao_m_enviada_tpl = fields.Many2one(related="company_id.gz_adesao_m_enviada_tpl", readonly=False)
    gz_adesao_m_enviada_ids = fields.Many2many(related="company_id.gz_adesao_m_enviada_ids", readonly=False)
    gz_adesao_m_assinado = fields.Boolean(related="company_id.gz_adesao_m_assinado", readonly=False)
    gz_adesao_m_assinado_tpl = fields.Many2one(related="company_id.gz_adesao_m_assinado_tpl", readonly=False)
    gz_adesao_m_assinado_ids = fields.Many2many(related="company_id.gz_adesao_m_assinado_ids", readonly=False)
    gz_adesao_m_atrasada = fields.Boolean(related="company_id.gz_adesao_m_atrasada", readonly=False)
    gz_adesao_m_atrasada_tpl = fields.Many2one(related="company_id.gz_adesao_m_atrasada_tpl", readonly=False)
    gz_adesao_m_atrasada_ids = fields.Many2many(related="company_id.gz_adesao_m_atrasada_ids", readonly=False)
    # Fundação a0 (15/10/2026; §2.4): os campos novos da unidade, para a tela de configuração.
    gz_adesao_nome_unidade = fields.Char(related="company_id.gz_adesao_nome_unidade", readonly=False)
    gz_adesao_whatsapp_recepcao = fields.Char(
        related="company_id.gz_adesao_whatsapp_recepcao", readonly=False)
    gz_adesao_recepcao_horario = fields.Char(
        related="company_id.gz_adesao_recepcao_horario", readonly=False)
    gz_adesao_janela_inicio = fields.Float(related="company_id.gz_adesao_janela_inicio", readonly=False)
    gz_adesao_janela_fim = fields.Float(related="company_id.gz_adesao_janela_fim", readonly=False)
    gz_adesao_lembrete_assinatura_horas = fields.Integer(
        related="company_id.gz_adesao_lembrete_assinatura_horas", readonly=False)
    gz_adesao_lembretes_assinatura_max = fields.Integer(
        related="company_id.gz_adesao_lembretes_assinatura_max", readonly=False)
    gz_adesao_docs_lembrete_horas = fields.Integer(
        related="company_id.gz_adesao_docs_lembrete_horas", readonly=False)
    gz_adesao_docs_lembretes_max = fields.Integer(
        related="company_id.gz_adesao_docs_lembretes_max", readonly=False)
    gz_adesao_parado_dias = fields.Integer(related="company_id.gz_adesao_parado_dias", readonly=False)
    gz_adesao_resumo_ativo = fields.Boolean(related="company_id.gz_adesao_resumo_ativo", readonly=False)
    gz_adesao_resumo_hora = fields.Float(related="company_id.gz_adesao_resumo_hora", readonly=False)
    # Técnico: só leitura também nas Configurações (a rotina do resumo é quem grava).
    gz_adesao_resumo_em = fields.Date(related="company_id.gz_adesao_resumo_em", readonly=True)
    gz_adesao_crm_user_id = fields.Many2one(related="company_id.gz_adesao_crm_user_id", readonly=False)
    # AD1M (15/10/2026): o aviso da tela quando a unidade não tem o próprio WhatsApp da recepção.
    gz_adesao_recepcao_aviso = fields.Char(
        "Aviso da recepção", compute="_compute_gz_adesao_recepcao_aviso",
        help="Aparece quando a unidade não tem o WhatsApp da recepção: diz qual número o rodapé "
             "e as telas estão usando no lugar (nunca o de outra unidade), ou que não há nenhum.")

    @api.depends("company_id", "gz_adesao_whatsapp_recepcao", "gz_adesao_whatsapp_suporte")
    def _compute_gz_adesao_recepcao_aviso(self):
        for rec in self:
            numero, _digitos, posicao = escolher_numero(
                rec.gz_adesao_whatsapp_recepcao, rec.gz_adesao_whatsapp_suporte,
                rec.company_id.phone)
            if posicao == 0:
                aviso = False
            elif posicao == 1:
                aviso = self.env._("Sem o WhatsApp da recepção: o rodapé das mensagens e as telas "
                                   "usam o WhatsApp de suporte desta unidade, %s.", numero)
            elif posicao == 2:
                aviso = self.env._("Sem o WhatsApp da recepção: o rodapé das mensagens e as telas "
                                   "usam o telefone desta unidade, %s.", numero)
            else:
                aviso = self.env._("Esta unidade não tem WhatsApp da recepção, nem de suporte, nem "
                                   "telefone: o rodapé das mensagens sai sem número. Preencha o "
                                   "WhatsApp da recepção.")
            rec.gz_adesao_recepcao_aviso = aviso

    # Limites contra abuso (02/10/2026): valores do SITE, não de cada unidade —
    # valem antes de a pessoa escolher o convênio.
    gz_adesao_limite_sessao_hora = fields.Integer(
        "CPFs diferentes por aparelho, por hora", default=8,
        config_parameter="gz_adesao.limite_sessao_hora")
    gz_adesao_limite_cpf_hora = fields.Integer(
        "Tentativas do mesmo CPF, por hora", default=4,
        config_parameter="gz_adesao.limite_cpf_hora")
    gz_adesao_limite_cpf_dia = fields.Integer(
        "Códigos enviados ao mesmo CPF, em 24 horas", default=6,
        config_parameter="gz_adesao.limite_cpf_dia")
    gz_adesao_limite_ip_hora = fields.Integer(
        "Tentativas por conexão de internet, por hora", default=15,
        config_parameter="gz_adesao.limite_ip_hora")
    # FW2 (22/10/2026): o código vai também por e-mail — teto por e-mail de destino e por conexão.
    gz_adesao_limite_codigo_email_dia = fields.Integer(
        "Códigos enviados ao mesmo e-mail, em 24 horas", default=6,
        config_parameter="gz_adesao.limite_codigo_email_dia")
    gz_adesao_limite_codigo_ip_hora = fields.Integer(
        "Códigos pedidos pela mesma conexão, por hora", default=20,
        config_parameter="gz_adesao.limite_codigo_ip_hora")

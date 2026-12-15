# -*- coding: utf-8 -*-
"""Pedido em andamento: acompanhar e alterar antes da conferência (10/10/2026).

O pedido enviado travava o CPF: quem fazia o pedido na sexta e lembrava de
mais um filho no sábado ouvia "já recebemos um pedido deste CPF" e esperava
a recepção abrir. Agora a família volta ao MESMO pedido e o altera até a
aprovação — inclui, corrige ou remove dependentes, e corrige os próprios
dados no cadastro novo.

Regras:
* a entrada é pelo código no celular JÁ CONFIRMADO do pedido (nunca num
  número digitado agora), ou pelo link pessoal que foi para esse celular;
* o OK final continua humano: alterar nunca aprova nada;
* termo ainda não assinado: é cancelado e refeito com todo mundo;
  termo assinado: vale para quem ele cobre, e o que mudou depois vai num
  termo complementar. A aprovação exige todos os termos assinados;
* um pedido por família: a alteração atualiza a mesma conferência (a mesma
  atividade, com o prazo recalculado), sem abrir outra.

Jornada do solicitante (upgrade do autoatendimento, tarefa AD2E, 15/10/2026 — decisao_admin
§1.3 "uma porta só", §2.6, §2.9):
* toda mensagem ao associado sai pela FILA (`_gz_avisar`), com o texto da unidade e o rodapé:
  no envio, "recebido" (há termo a assinar) ou "em aprovação" (nada a assinar); a alteração é
  um fato novo (chave `:alt:<n>`); "assinar" no reenvio e no termo novo;
* o link pessoal (`/adesao/r/<id>/<token>`) é a porta única: assina, acompanha e altera. Vários
  valem ao mesmo tempo (um por mensagem, até 10, 60 dias cada): o link novo não mata o que já
  chegou ao celular (F7). Pedido encerrado: ainda mostra a situação por 7 dias;
* termo recusado ou vencido devolve o pedido à conferência (`pendente` + `termo_alerta`) e a
  saída é um termo NOVO (`_gz_novo_termo`), pela equipe ou pelo link pessoal;
* horas e "quando a equipe confere" no fuso da UNIDADE (`res.company._gz_fuso`, A19).
"""
import hmac
import logging
import secrets
from datetime import timedelta

import pytz

from odoo.fields import Domain
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

from odoo.addons.gz_clinica.models.contato import chave_celular, email_normalizado
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca
from odoo.addons.whatsapp_mkt.models.wl_provider import modo_restrito

from .adesao import CODIGO_TENTATIVAS, CODIGO_VALIDADE_MIN, TERMO_FORA, so_digitos
from .cadastro import CANAL_EQUIPE, CANAL_PAGINA

_logger = logging.getLogger(__name__)

ESTADOS_ABERTOS = ("aguardando_assinatura", "pendente")
LINHAS_DO_PEDIDO = ("novo", "aguardando", "conferencia")
#: 28/10/2026 (dono): 6 códigos de ver/alterar/assinar em 24 h por pedido (eram 4); o reenvio enquanto
#: o código anterior ainda vale NÃO conta, e a recepção pode liberar (`_gz_liberar_codigos`)
EDICAO_CODIGOS_DIA = 6
#: cada link pessoal vale 60 dias; no máximo 10 válidos por pedido (o 11º derruba o mais antigo)
ACOMPANHAR_DIAS = 60
ACOMPANHAR_MAX = 10
#: pedido aprovado ou encerrado: o link pessoal ainda mostra a situação por 7 dias
ACOMPANHAR_ENCERRADO_DIAS = 7
REENVIO_ASSINATURA_MIN = 10
MAX_DEPENDENTES = 10
#: motivos de `termo_alerta` → momento da mensagem ao associado
TERMO_PROBLEMAS = ("recusado", "vencido")
#: as linhas que o alerta põe em "O que conferir" começam assim (e saem com o termo novo)
ALERTA_PREFIXO = "Termo com problema: "
#: dados do titular que estão no termo: mudou depois de assinado, assina de novo
CAMPOS_DO_TERMO = ("t_nome", "t_nascimento", "t_sexo", "t_cep", "t_endereco", "t_numero",
                   "t_complemento", "t_bairro", "t_cidade", "t_uf", "t_uc")
#: os dados do dependente que a pessoa corrige (e que estão no termo); a filiação entrou em 19/10/2026
CAMPOS_DEPENDENTE = ("nome", "data_nascimento", "cpf", "sexo", "parentesco", "nome_mae", "nome_pai")
#: obra 0811 (O7 do dono): depois de assinado, o contato só muda pelo "Atualizar contato"
TEXTO_CONTATO_DEPOIS_DE_ASSINADO = ("Depois de assinado, o celular e o e-mail só mudam pelo "
                                    "Atualizar contato, com a pessoa presente.")


class GzClinicaAdesaoEdicao(models.Model):
    _inherit = "gz.clinica.adesao"

    alterada_em = fields.Datetime("Alterada pelo associado em", readonly=True, copy=False)
    alteracoes = fields.Integer("Alterações pelo associado", readonly=True, copy=False)
    titular_assinar_de_novo = fields.Boolean(readonly=True, copy=False)
    edicao_envios = fields.Integer(readonly=True, copy=False)
    edicao_envios_desde = fields.Datetime(readonly=True, copy=False)
    edicao_codigo_pendente = fields.Boolean(readonly=True, copy=False)
    # 28/10/2026: a recepção liberou novos códigos (correção, devolução ou o botão da ficha) — os
    # tetos de 24 h (deste pedido, do CPF e do e-mail) contam só a partir daqui
    codigo_liberado_em = fields.Datetime("Códigos liberados pela recepção em", readonly=True,
                                         copy=False)
    acompanhar_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    acompanhar_expira = fields.Datetime(readonly=True, copy=False)
    aviso_titular = fields.Text(
        readonly=True, copy=False,
        help="OBSOLETO desde 19.0.5.8.0: as mensagens ao associado saem pela fila (Mensagens do "
             "pedido); a migração converte o que havia e zera este campo.")
    reenvio_assinatura_em = fields.Datetime(readonly=True, copy=False)
    parado_avisado_em = fields.Datetime("Aviso de termo parado em", readonly=True, copy=False)
    # Fundação a0 (15/10/2026; decisao_admin §2.4): a AD2E é a dona do comportamento.
    termo_alerta = fields.Selection(
        [("recusado", "Termo recusado"), ("vencido", "Prazo de assinatura vencido")],
        "Problema no termo", readonly=True, index=True, copy=False,
        help="O titular recusou o termo ou o prazo de assinar venceu. Gere um termo novo (botão) "
             "ou encerre o pedido. Some quando o termo novo é assinado.")
    # FE3 (19/10/2026, Ce2-M2): o termo do pedido que NÃO saiu (envio falhou: ex. a unidade sem
    # telefone nem e-mail para o canal do encarregado) — o "Gerar novo termo" passa a valer também
    # para ele (o aviso "Termo não gerado" manda usá-lo; antes, o botão sumia e o método recusava).
    gz_termo_nao_saiu = fields.Boolean(
        "Termo não gerado", compute="_compute_gz_termo_nao_saiu",
        help="Um termo deste pedido não saiu (o motivo está no aviso \"Termo não gerado\"). "
             "Corrigido o dado, use \"Gerar novo termo\".")
    acompanhar_tokens = fields.Json(
        readonly=True, copy=False, groups="base.group_system",
        help="Impressões dos links pessoais ainda válidos (um por mensagem).")

    @api.depends("estado", "termo_ids.estado", "termo_ids.envio_erro", "contrato_id.estado",
                 "contrato_id.envio_erro")
    def _compute_gz_termo_nao_saiu(self):
        for rec in self:
            rec.gz_termo_nao_saiu = bool(rec.id and rec.estado in ESTADOS_ABERTOS
                                         and rec._gz_termos_que_nao_sairam())

    def _gz_termos_que_nao_sairam(self):
        """Os termos do pedido que não chegaram a sair: ainda em rascunho ou gerados, sem pedido
        de assinatura, com o motivo do envio que falhou (`envio_erro`, gravado só pelo envio)."""
        self.ensure_one()
        return self._gz_termos().filtered(
            lambda c: c.estado in ("rascunho", "gerado") and c.envio_erro)

    # ── Achar o pedido em andamento ───────────────────────────────────
    @api.model
    def _gz_em_curso(self, cpf=None, titular=None):
        """O pedido aberto (enviado e ainda não aprovado nem cancelado) deste
        CPF ou titular. Sem janela de tempo (10/10/2026): com 30 dias, um
        pedido parado deixava de contar e um segundo pedido entrava."""
        dominio = [("estado", "in", ESTADOS_ABERTOS)]
        if cpf:
            dominio.append(("cpf", "=", so_digitos(cpf)))
        elif titular:
            dominio.append(("titular_id", "=", titular.id))
        else:
            return self.browse()
        return self.sudo().search(dominio, order="id desc", limit=1)

    def _gz_celular_do_pedido(self):
        """O celular CONFIRMADO do pedido (o que recebeu o código no envio). No pedido de titular
        ativo, o celular atual do cadastro (BUG-12, `_gz_celular_do_cadastro_atual`): o código vai
        ao mesmo número das mensagens (revisão do N2b, Menor 6)."""
        self.ensure_one()
        return self._gz_celular_do_cadastro_atual() or self._gz_celular_formatado() \
            or self.titular_id.phone or False

    # ── Código para alterar ───────────────────────────────────────────
    def _gz_enviar_codigo_edicao(self, ip=None):
        """Código para ver e alterar o pedido, SEMPRE no celular já
        confirmado — quem trocou de número fala com a recepção.

        FW2 (22/10/2026): o MESMO código também pelo e-mail (primeiro, na hora) — é este o "código
        novo" depois do Corrigir/Devolver da Gestão de Contratos e o de assinar em outro aparelho.
        Devolve o final do celular; o aviso da tela fica em `codigo_aviso`. A linha do pedido é
        travada antes (duas abas: um código só)."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()
        registro.invalidate_recordset()
        if registro.estado not in ESTADOS_ABERTOS:
            raise UserError(_("Este pedido já foi conferido e não pode mais ser alterado. "
                              "Fale com a recepção."))
        agora = fields.Datetime.now()
        envios, desde = registro.edicao_envios, registro.edicao_envios_desde
        if not desde or desde < agora - timedelta(days=1):
            envios, desde = 0, agora
        # 28/10/2026 (dono): o reenvio enquanto o código anterior ainda vale não gasta o limite
        # (a pessoa não viu chegar e tocou em "Reenviar"); os tetos por CPF, e-mail e conexão
        # (`_gz_codigo_tetos`) continuam contando todo envio — não vira spam.
        reenvio = bool(registro.edicao_codigo_pendente and registro.codigo_expira
                       and registro.codigo_expira > agora
                       and registro.codigo_tentativas < CODIGO_TENTATIVAS)
        if envios >= EDICAO_CODIGOS_DIA and not reenvio:
            raise UserError(registro._gz_texto_limite_codigos(desde + timedelta(days=1)))
        celular = registro._gz_celular_do_pedido()
        if not celular and not registro._gz_email_destino_codigo():
            raise UserError(_("Não há celular confirmado neste pedido. Fale com a recepção."))
        if registro.edicao_codigo_pendente and registro.codigo_expira \
                and registro.codigo_expira > agora and registro.codigo_tentativas < CODIGO_TENTATIVAS:
            repetido = registro._gz_codigo_repetido(celular, registro._gz_email_destino_codigo())
            if repetido:
                return so_digitos(celular)[-4:]
        codigo = "%06d" % secrets.randbelow(1000000)
        # O texto da unidade (momento `codigo_edicao`), com o rodapé; o código só existe em
        # memória e sai na hora (a pessoa espera na tela): nunca entra na fila.
        registro._gz_disparar_codigo(celular, registro._gz_mensagem_texto(
            "codigo_edicao", {"codigo": codigo, "minutos": CODIGO_VALIDADE_MIN}),
            codigo=codigo, minutos=CODIGO_VALIDADE_MIN, momento="edicao", ip=ip)
        registro.write({
            "codigo_hash": registro._gz_hash("edicao:" + codigo),
            "codigo_expira": agora + timedelta(minutes=CODIGO_VALIDADE_MIN),
            "codigo_tentativas": 0, "edicao_envios": envios + (0 if reenvio else 1),
            "edicao_envios_desde": desde, "edicao_codigo_pendente": True,
        })
        return so_digitos(celular)[-4:]

    def _gz_texto_limite_codigos(self, libera_em):
        """A frase do limite com a HORA em que volta a valer (no fuso da unidade) — "hoje"/
        "amanhã" enganava: a conta é de 24 h desde o primeiro código."""
        self.ensure_one()
        hoje = self._gz_hora_local(fields.Datetime.now(), "%d/%m")
        dia = self._gz_hora_local(libera_em, "%d/%m")
        hora = self._gz_hora_local(libera_em, "%H:%M")
        quando = _("a partir das %s") % hora if dia == hoje else \
            _("a partir de %(d)s às %(h)s") % {"d": dia, "h": hora}
        return _("Você pediu muitos códigos. Tente de novo %s ou fale com a recepção, que pode "
                 "liberar um novo código na hora.") % quando

    def _gz_codigo_bloqueado(self):
        """(bloqueado, quando libera) — o associado não consegue pedir código agora: o limite
        deste pedido (24 h) ou os tetos do CPF/e-mail. Para a recepção ver e liberar."""
        self.ensure_one()
        registro = self.sudo()
        agora = fields.Datetime.now()
        desde = registro.edicao_envios_desde
        if desde and desde >= agora - timedelta(days=1) \
                and registro.edicao_envios >= EDICAO_CODIGOS_DIA:
            return True, desde + timedelta(days=1)
        try:
            registro._gz_codigo_tetos(registro._gz_email_destino_codigo(), None)
        except UserError:
            return True, False
        return False, False

    def _gz_liberar_codigos(self, motivo):
        """28/10/2026 (dono): a recepção libera novos códigos — zera a conta de 24 h deste pedido
        e faz os tetos do CPF e do e-mail contarem só a partir de agora. Chamado pela correção,
        pela devolução e pelo botão "Liberar novo código" da Gestão de Contratos."""
        self.ensure_one()
        registro = self.sudo()
        registro.write({"edicao_envios": 0, "edicao_envios_desde": False,
                        "codigo_liberado_em": fields.Datetime.now()})
        registro.message_post(body=_("Códigos liberados: %s. O associado pode pedir um código "
                                     "novo agora.") % motivo, subtype_xmlid="mail.mt_note")
        return True

    def _gz_conferir_codigo_edicao(self, codigo):
        """Devolve o token de acesso da página, ou levanta UserError."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado not in ESTADOS_ABERTOS or not registro.edicao_codigo_pendente:
            raise UserError(_("Peça o código primeiro."))
        if not registro.codigo_expira or registro.codigo_expira < fields.Datetime.now():
            raise UserError(_("O código expirou. Peça um novo."))
        if registro.codigo_tentativas >= CODIGO_TENTATIVAS:
            raise UserError(_("Tentativas esgotadas. Peça um novo código."))
        registro.codigo_tentativas += 1
        if not hmac.compare_digest(registro.codigo_hash or "",
                                   registro._gz_hash("edicao:" + so_digitos(codigo))):
            restantes = CODIGO_TENTATIVAS - registro.codigo_tentativas
            raise UserError(_("Código incorreto. Restam %s tentativa(s).") % restantes)
        token = secrets.token_urlsafe(24)
        registro.write({"codigo_hash": False, "edicao_codigo_pendente": False,
                        "acesso_hash": registro._gz_hash(token)})
        registro._gz_codigo_confirmado()          # FW2: o celular conta só com o WhatsApp aceito
        return token

    def _gz_abrir_para_editar(self):
        """Acesso já provado por outro caminho (link do convite, portal
        logado): devolve o token da página."""
        self.ensure_one()
        token = secrets.token_urlsafe(24)
        self.sudo().acesso_hash = self._gz_hash(token)
        return token

    # ── Link pessoal: acompanhar o pedido ─────────────────────────────
    def _gz_link_acompanhar(self):
        """O link pessoal do pedido (assinar, acompanhar, alterar), para UMA mensagem.

        Vários valem ao mesmo tempo (F7): cada mensagem leva o seu, e o link novo não mata o que
        já chegou ao celular — era o mecanismo do A2. Só a impressão (HMAC) fica no pedido, com o
        prazo; no máximo `ACOMPANHAR_MAX` (o mais antigo sai). Sem argumentos: a fila chama
        como variável `{link_pedido}` (o token só nasce se o texto a usa)."""
        self.ensure_one()
        registro = self.sudo()
        agora = fields.Datetime.now()
        token = secrets.token_urlsafe(24)
        validos = registro._gz_acompanhar_validos(agora)
        validos.append({"h": registro._gz_hash("acompanhar:" + token),
                        "ate": fields.Datetime.to_string(agora + timedelta(days=ACOMPANHAR_DIAS))})
        registro.acompanhar_tokens = validos[-ACOMPANHAR_MAX:]
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/adesao/r/%s/%s" % (base, self.id, token)

    def _gz_acompanhar_validos(self, agora):
        """As impressões dos links pessoais ainda no prazo: [{"h", "ate"}] (o que venceu sai)."""
        self.ensure_one()
        validos = []
        for item in self.sudo().acompanhar_tokens or []:
            if not isinstance(item, dict) or not item.get("h"):
                continue
            try:
                ate = fields.Datetime.to_datetime(item.get("ate"))
            except (TypeError, ValueError):
                continue
            if ate and ate >= agora:
                validos.append({"h": item["h"], "ate": fields.Datetime.to_string(ate)})
        return validos

    def _gz_acompanhar_aberto(self, agora):
        """O link pessoal ainda abre? Pedido em andamento, sim; aprovado ou encerrado, por mais
        `ACOMPANHAR_ENCERRADO_DIAS` (a pessoa vê o resultado); antes do envio, não."""
        self.ensure_one()
        if self.estado in ESTADOS_ABERTOS:
            return True
        if self.estado not in ("concluida", "cancelada"):
            return False
        encerrado = self._gz_encerrado_em()
        return bool(encerrado) and encerrado + timedelta(days=ACOMPANHAR_ENCERRADO_DIAS) >= agora

    def _gz_encerrado_em(self):
        """Quando o pedido foi aprovado (`concluida_em`) ou encerrado (o histórico do campo
        Situação; sem ele, a última gravação do pedido)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado == "concluida" and registro.concluida_em:
            return registro.concluida_em
        campo = self.env["ir.model.fields"]._get(self._name, "estado")
        rotulo = dict(self._fields["estado"].selection).get(registro.estado)
        historico = self.env["mail.tracking.value"].sudo().search([
            ("field_id", "=", campo.id), ("new_value_char", "=", rotulo),
            ("mail_message_id.model", "=", self._name),
            ("mail_message_id.res_id", "=", registro.id)], order="id desc", limit=1)
        return historico.mail_message_id.date or registro.write_date

    def _gz_acompanhar_ok(self, token):
        """O token é de um link pessoal válido deste pedido? (Os novos, em `acompanhar_tokens`, e
        o de antes desta versão, `acompanhar_hash`, até vencer.)"""
        self.ensure_one()
        registro = self.sudo()
        agora = fields.Datetime.now()
        if not token or not registro._gz_acompanhar_aberto(agora):
            return False
        impressao = registro._gz_hash("acompanhar:" + token)
        candidatas = [item["h"] for item in registro._gz_acompanhar_validos(agora)]
        if registro.acompanhar_hash and registro.acompanhar_expira \
                and registro.acompanhar_expira >= agora:
            candidatas.append(registro.acompanhar_hash)
        valido = False
        for candidata in candidatas:                     # todas: o tempo não diz qual casou
            valido = hmac.compare_digest(candidata, impressao) or valido
        return valido

    def _gz_termos_a_assinar(self):
        """Os termos do pedido que ainda esperam a assinatura (assinável ou não)."""
        self.ensure_one()
        return self._gz_termos().filtered(lambda c: c.estado != "assinado")

    def _gz_programar_aviso_titular(self):
        """Depois do envio, UMA mensagem ao celular confirmado, pela fila (decisao_admin §1.3,
        "uma porta só"): "recebido" com o link pessoal, se há termo a assinar (o `gz_sign` não
        manda o link dele: `_gz_sign_entrega_propria`); senão "em aprovação"."""
        super()._gz_programar_aviso_titular()
        for rec in self.sudo():
            if rec.estado not in ESTADOS_ABERTOS:
                continue
            if rec._gz_troca_a_confirmar():
                # 1710c (C1-1): sem termo e sem o nome do cadastro até a equipe confirmar a troca.
                rec._gz_avisar("troca_celular", chave="troca_celular:envio")
            elif rec._gz_termos_a_assinar():
                rec._gz_avisar("recebido", chave="recebido:envio")
            else:
                rec._gz_avisar("em_aprovacao", chave="em_aprovacao:envio")
        return True

    # ── O que a página mostra ─────────────────────────────────────────
    def _gz_quando_confere(self, agora=None):
        """Até quando a equipe confere (`{prazo}`, tela final, situação do pedido): o PRAZO do
        pedido (`prazo_em`, de `_gz_prazo`: as horas de `gz_adesao_prazo_horas` da unidade, pelo
        calendário de trabalho se ela conta só o horário comercial), na hora local da UNIDADE
        (`res.company._gz_fuso`, A19 — nunca a do usuário, do público ou da rotina): "hoje até
        17h", "amanhã até 12h", "até 20/10 às 12h". Atrasada ou prazo passado: "o quanto antes".

        * na conferência sem `prazo_em` (pedido antigo, aviso à equipe que falhou): o prazo que
          vale desde a entrada na conferência (`enviada_em`);
        * antes da conferência (termo a assinar), o prazo ainda não corre: a frase diz o
          tamanho dele ("em até 2 horas de expediente"), nunca um horário que uma assinatura
          feita mais tarde não cumpriria.
        O minuto é arredondado para cima: a frase nunca promete antes do prazo real.

        Auditoria 16/10 (achado 11): a frase era o início do próximo expediente, e não o prazo:
        com 24 h de prazo dizia "confere hoje"; às 16h30 de 2 h de prazo, também "hoje"."""
        self.ensure_one()
        registro = self.sudo()
        if registro.atrasada:
            return self.env._("o quanto antes")
        agora = agora or fields.Datetime.now()
        prazo = registro.prazo_em
        if not prazo and registro.estado == "pendente" and registro.enviada_em:
            prazo = registro._gz_prazo(registro.enviada_em)
        if not prazo:
            return registro._gz_prazo_tamanho()
        if prazo.second or prazo.microsecond:
            prazo = prazo.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if prazo <= agora:
            return self.env._("o quanto antes")
        fuso = registro._gz_empresa()._gz_fuso()
        local = pytz.utc.localize(prazo).astimezone(fuso)
        hora = ("%dh%02d" % (local.hour, local.minute)).replace("h00", "h")
        hoje = pytz.utc.localize(agora).astimezone(fuso).date()
        if local.date() == hoje:
            return self.env._("hoje até %s", hora)
        if local.date() == hoje + timedelta(days=1):
            return self.env._("amanhã até %s", hora)
        return self.env._("até %(data)s às %(hora)s", data=local.strftime("%d/%m"), hora=hora)

    def _gz_prazo_tamanho(self):
        """O tamanho do prazo da unidade, quando ele ainda não corre: "em até 2 horas", "em até
        1h30 de expediente" (com o horário comercial e o calendário, como em `_gz_prazo`)."""
        self.ensure_one()
        empresa = self.sudo()._gz_empresa()
        minutos = max(1, int(round(empresa._gz_adesao_prazo_horas_efetivo() * 60)))
        horas, resto = divmod(minutos, 60)
        if not horas:
            tamanho = self.env._("%s minutos", resto) if resto > 1 else self.env._("1 minuto")
        elif resto:
            tamanho = "%dh%02d" % (horas, resto)
        else:
            tamanho = self.env._("%s horas", horas) if horas > 1 else self.env._("1 hora")
        if empresa.gz_adesao_horario_comercial and empresa.resource_calendar_id:
            return self.env._("em até %s de expediente", tamanho)
        return self.env._("em até %s", tamanho)

    def _gz_faltam_documentos(self):
        self.ensure_one()
        if self.tipo != "cadastro":
            return []
        rotulos = dict(self.FOTOS)
        return [_(rotulos[campo]) for campo in self._gz_fotos_faltando()]

    def _gz_situacao_publica(self, detalhe=False):
        """A situação do pedido para a página, numa frase que diz o próximo
        passo. Sem `detalhe` (antes do código), nenhum dado pessoal.

        Termo recusado ou vencido (`termo_alerta`): a frase diz o que houve e `novo_termo`
        oferece o termo novo (rota `/adesao/api/pedido/novo_termo`, com código ou link
        pessoal); o termo recusado ou vencido não se assina (`assinar` falso)."""
        self.ensure_one()
        registro = self.sudo()
        aberto = registro.estado in ESTADOS_ABERTOS
        alerta = registro.termo_alerta if aberto else False
        assinar = bool(aberto and not alerta and registro._gz_termos_a_assinar())
        quando = registro._gz_quando_confere() if aberto else ""
        if registro.estado == "concluida":
            titulo, texto = _("Pedido aprovado"), _(
                "A equipe conferiu e aprovou o seu pedido. Avisamos pelo WhatsApp.")
        elif registro.estado == "cancelada":
            titulo, texto = _("Pedido encerrado"), _(
                "Este pedido foi encerrado. Dúvidas? Fale com a recepção.")
        elif alerta == "recusado":
            titulo = _("Você recusou o termo")
            texto = _("O termo do seu pedido %s não foi assinado e, sem a assinatura, o pedido "
                      "não segue. Foi engano? Peça um termo novo.") % registro.name
        elif alerta == "vencido":
            titulo = _("O prazo para assinar terminou")
            texto = _("O prazo para assinar o termo do seu pedido %s terminou. Para continuar, "
                      "peça um termo novo.") % registro.name
        elif aberto and registro._gz_troca_a_confirmar():
            # 1710c (C1-1): a troca de número ainda não foi confirmada — nada do cadastro.
            titulo = _("A recepção vai confirmar o celular")
            texto = _("Recebemos o seu pedido %s. Como o celular informado ainda não está no "
                      "cadastro, a recepção da unidade confirma a troca de número com o titular "
                      "antes de enviar o termo para assinar.") % registro.name
        elif assinar:
            titulo = _("Falta a sua assinatura")
            texto = _("O seu pedido %(p)s está guardado. Falta assinar o termo: leva 1 minuto. "
                      "Depois da assinatura, a equipe confere %(q)s.") % {
                          "p": registro.name, "q": quando}
        else:
            titulo = _("O seu pedido está na conferência")
            texto = _("Recebemos o seu pedido %(p)s. A equipe confere %(q)s e avisa pelo "
                      "WhatsApp. Até lá, você ainda pode alterá-lo.") % {
                          "p": registro.name, "q": quando}
        # FN4 (2110b): o pedido já foi assinado (há termo assinado e nenhum a assinar) — a página
        # não mostra o "Prefiro fazer com ajuda" (regra do dono: depois de assinar, sem o botão).
        termos = registro._gz_termos()
        assinado = bool(termos) and not termos.filtered(lambda c: c.estado != "assinado")
        dados = {"numero": registro.name, "estado": registro.estado, "titulo": titulo,
                 "texto": texto, "assinar": assinar, "quando": quando,
                 "novo_termo": bool(alerta), "alterar": aberto, "assinado": assinado}
        if detalhe:
            dados["nomes"] = [(l.nome or "").split()[0] for l in registro.dependente_ids
                              if l.situacao in LINHAS_DO_PEDIDO + ("incluido",)]
            dados["faltam"] = registro._gz_faltam_documentos()
        return dados

    def _gz_info_edicao(self):
        """O formulário de alteração: o pedido como está."""
        self.ensure_one()
        registro = self.sudo()
        info = registro._gz_info_formulario()
        if registro.tipo == "cadastro":
            info.update(titular_salvo=True, salvos=registro._gz_dados_salvos())
        info.update({
            "edicao": True, "pedido": registro._gz_situacao_publica(detalhe=True),
            "faltam": registro._gz_faltam_documentos(),
            "pedidos": [l._gz_para_pagina() for l in registro.dependente_ids
                        if l.situacao in LINHAS_DO_PEDIDO],
        })
        return info

    # ── Reenviar a assinatura, termo novo, termo recusado ou vencido ───
    def _gz_reenviar_assinatura(self, manual=False):
        """"Reenviar" da página (com código ou link pessoal): a mensagem "assinar", pela fila,
        com o link pessoal. Termo recusado ou vencido não se reabre: vira termo NOVO. Um a cada
        poucos minutos (o teto de WhatsApp da clínica é de todos)."""
        self.ensure_one()
        if modo_restrito(self.env) and not manual:
            # FW1: pedido pela PÁGINA (o próprio associado) é envio automático — no modo restrito
            # do WhatsApp não sai. A página assina com o código; o Reenviar da equipe passa
            # `manual=True` (argumento do servidor).
            raise UserError(_("No momento não mandamos o link pelo WhatsApp. Assine por esta "
                              "página (com o código no celular) ou fale com a recepção."))
        registro = self.sudo()
        agora = fields.Datetime.now()
        if registro.reenvio_assinatura_em and \
                registro.reenvio_assinatura_em > agora - timedelta(minutes=REENVIO_ASSINATURA_MIN):
            raise UserError(_("Acabamos de reenviar. Confira o seu WhatsApp; se não chegar, "
                              "tente de novo em alguns minutos."))
        if registro.estado not in ESTADOS_ABERTOS:
            raise UserError(_("Este pedido já foi conferido ou encerrado. Dúvidas? Fale com a "
                              "recepção."))
        # 2611a (OD-04): o termo que NÃO saiu (envio falhou) também vira termo novo no Reenviar
        if registro.termo_alerta or registro._gz_termo_com_problema()[1] \
                or registro._gz_termos_que_nao_sairam():
            self.env["gz.clinica.adesao.envio"].flush_model()
            self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_clinica_adesao_envio")
            ultimo = self.env.cr.fetchone()[0]
            registro._gz_novo_termo()
            if manual:
                # FW1: o envio pedido é o link do termo novo ("assinar"), e só ele vira manual —
                # os outros avisos que o termo novo disparar continuam automáticos.
                registro.envio_ids.filtered(
                    lambda e: e.id > ultimo and e.momento == "assinar"
                    and e.destinatario == "solicitante")._gz_reabrir_como_manual()
        elif registro._gz_termo_para_assinar():
            registro._gz_avisar("assinar", chave="assinar:reenvio:%s" % fields.Datetime.to_string(agora),
                                manual=manual)
        else:
            raise UserError(_("Não há termo esperando a sua assinatura. Fale com a recepção."))
        registro.reenvio_assinatura_em = agora
        return True

    def action_novo_termo(self):
        """Botão "Gerar novo termo" (termo recusado ou vencido): a equipe gera o termo novo, que
        vai ao associado pela fila ("assinar"). Confere o acesso ANTES do `sudo` (a secretária só
        faz isso nos pedidos da unidade dela) e registra quem clicou."""
        self.check_access("write")
        usuario = self.env.user
        for rec in self:
            rec.sudo().with_context(gz_autor_id=usuario.partner_id.id,
                                    gz_autor_nome=usuario.name)._gz_novo_termo()
        return True

    def _gz_novo_termo(self):
        """Um termo NOVO para o pedido com termo recusado ou vencido (decisao_admin §1.3: o
        recusado não se reabre; é o caminho de `_gz_refazer_termos`, forçado). O pedido volta a
        esperar a assinatura (ou fica na conferência, se há linha a conferir), o alerta some e a
        mensagem "assinar" vai pela fila. Tudo ou nada: termo que não nasce não muda nada."""
        self.ensure_one()
        registro = self.sudo()
        self.env.cr.execute("SELECT id FROM gz_clinica_adesao WHERE id = %s FOR UPDATE",
                            (registro.id,))
        registro.invalidate_recordset(["estado", "termo_alerta"])
        if registro.estado not in ESTADOS_ABERTOS:
            raise UserError(_("Este pedido já foi conferido ou encerrado. Dúvidas? Fale com a "
                              "recepção."))
        nao_saiu = registro._gz_termos_que_nao_sairam()
        if not (registro.termo_alerta or registro._gz_termo_com_problema()[1] or nao_saiu):
            raise UserError(_("Este pedido não tem termo recusado, vencido nem que deixou de ser "
                              "gerado: o termo atual continua valendo."))
        antes = registro._gz_termos()
        with self.env.cr.savepoint():
            erro = registro._gz_refazer_termos(forcar=True)
            novos = registro._gz_termos_a_assinar() - antes
            # FE3 (Ce2-M2): o termo novo que também não saiu (o dado ainda falta) não conta como
            # gerado — diz o motivo e nada muda.
            falhou = novos.filtered("envio_erro")[:1]
            if erro or not novos or falhou:
                raise UserError(_("O termo novo não pôde ser gerado: %s") % (
                    erro or falhou.envio_erro
                    or _("confira o modelo do termo nas configurações.")))
        if nao_saiu:
            registro.activity_ids.filtered(
                lambda a, r=registro._gz_resumo_termo_nao_gerado(): a.summary == r
            ).action_feedback(feedback=_("Termo novo gerado: %s.") % ", ".join(
                novos.mapped("display_name")))
        autor = self.env.context.get("gz_autor_nome")
        registro._gz_voltar_a_assinatura(_("Termo novo gerado (%(t)s) %(q)s em %(d)s.") % {
            "t": ", ".join(novos.mapped("display_name")),
            "q": _("por %s") % autor if autor else _("pelo link pessoal do associado"),
            "d": registro._gz_hora_local(fields.Datetime.now())})
        registro._gz_avisar("assinar", chave="assinar:novo:%s" % novos.sorted("id")[-1].id)
        return novos

    def _gz_termo_com_problema(self):
        """(termo, motivo) do termo recusado ou vencido que trava o pedido, ou (vazio, False).

        Trava quando é mais novo que todo termo ainda vivo do pedido: um recusado que já ganhou
        termo novo (assinado ou a assinar) não trava mais nada."""
        self.ensure_one()
        registro = self.sudo()
        termos = registro.termo_ids | registro.contrato_id
        vencido = (lambda c: c.estado not in TERMO_FORA + ("assinado",)
                   and c.request_id.state == "vencido")
        problemas = termos.filtered(lambda c: c.estado == "recusado" or vencido(c))
        vivos = registro._gz_termos() - problemas
        ultimo = problemas.sorted("id")[-1:]
        if ultimo and ultimo.id > max(vivos.ids or [0]):
            return ultimo, "recusado" if ultimo.estado == "recusado" else "vencido"
        return termos.browse(), False

    def _gz_termo_problema(self, contrato, motivo):
        """O titular recusou o termo (`recusado`) ou o prazo de assinar venceu (`vencido`): o
        pedido volta para a conferência (`pendente`) com o alerta, a equipe da unidade recebe a
        tarefa e o associado, a mensagem com o link para pedir um termo novo (A4).

        Contexto `gz_termo_sem_aviso` (migração): só o estado, o alerta e a nota no histórico —
        nenhuma mensagem a ninguém; o prazo já vencido faz a rotina de prazo avisar a equipe."""
        if motivo not in TERMO_PROBLEMAS:
            raise ValueError("Motivo de termo desconhecido: %r." % motivo)
        sem_aviso = gz_marca(self.env, "gz_termo_sem_aviso")
        agora = fields.Datetime.now()
        raiz = self.env.ref("base.partner_root").id
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
        for rec in self.sudo().filtered(lambda a: a.estado in ESTADOS_ABERTOS):
            quando = rec._gz_hora_local(agora)
            if motivo == "recusado":
                alerta = _("%(p)sO titular recusou o termo %(t)s em %(q)s. Ligue para a família: "
                           "gere um termo novo (botão \"Gerar novo termo\") ou encerre o pedido.")
            else:
                alerta = _("%(p)sO prazo para assinar o termo %(t)s terminou em %(q)s. Ligue para "
                           "a família: gere um termo novo (botão \"Gerar novo termo\") ou encerre "
                           "o pedido.")
            alerta = alerta % {"p": ALERTA_PREFIXO, "t": contrato.display_name, "q": quando}
            outras = [linha for linha in (rec.motivo_pendencia or "").split("\n")
                      if linha and not linha.startswith(ALERTA_PREFIXO)]
            rec.write({
                "estado": "pendente", "termo_alerta": motivo, "enviada_em": agora,
                "prazo_em": agora if sem_aviso else rec._gz_prazo(agora),
                "escalada_em": False, "atrasada": False,
                "motivo_pendencia": "\n".join([alerta] + outras),
            })
            if sem_aviso:
                rec.message_post(body=html_escape(alerta), message_type="notification",
                                 subtype_xmlid="mail.mt_note", author_id=raiz)
                continue
            responsaveis = rec._gz_empresa()._gz_adesao_responsaveis()
            titulo = _("Termo recusado") if motivo == "recusado" else _("Prazo de assinatura vencido")
            rec.message_post(body=html_escape(alerta), subject=titulo,
                             message_type="notification", subtype_xmlid="mail.mt_comment",
                             partner_ids=responsaveis.partner_id.ids, author_id=raiz)
            resumo = "%s: %s" % (titulo, rec.t_nome or rec.titular_id.name or rec.name)
            prazo_dia = rec._gz_empresa()._gz_hoje()
            for usuario in responsaveis:
                existente = rec.activity_ids.filtered(
                    lambda a, u=usuario: a.user_id == u and (not tipo or a.activity_type_id == tipo))
                if existente:
                    existente.write({"summary": resumo, "note": html_escape(alerta),
                                     "date_deadline": prazo_dia})
                    continue
                rec.activity_schedule(activity_type_id=tipo.id if tipo else False,
                                      summary=resumo, note=html_escape(alerta),
                                      user_id=usuario.id, date_deadline=prazo_dia)
            rec._gz_avisar("termo_%s" % motivo, chave="termo_%s:%s" % (motivo, contrato.id))
        return True

    def _gz_avisar_em_aprovacao(self):
        """Assinou o que faltava e o pedido está na conferência: "em aprovação" ao associado,
        pela fila — um fato por termo assinado (`em_aprovacao:<nº de termos assinados>`). O alerta
        de termo recusado/vencido, se já resolvido, some."""
        for rec in self.sudo().filtered(lambda a: a.estado == "pendente"):
            if rec._gz_termos_a_assinar():
                continue
            if rec.termo_alerta and not rec._gz_termo_com_problema()[1]:
                rec.write({"termo_alerta": False, "motivo_pendencia": "\n".join(
                    linha for linha in (rec.motivo_pendencia or "").split("\n")
                    if linha and not linha.startswith(ALERTA_PREFIXO)) or False})
            assinados = rec._gz_termos().filtered(lambda c: c.estado == "assinado")
            rec._gz_avisar("em_aprovacao", chave="em_aprovacao:%s" % len(assinados))
        return True

    def _gz_voltar_a_assinatura(self, nota):
        """O termo voltou a valer (termo novo, ou prazo prorrogado e reenviado): o alerta some e,
        sem linha a conferir, o pedido volta a esperar a assinatura (a conferência de antes
        perdeu o objeto: a nova nasce com a assinatura)."""
        self.ensure_one()
        registro = self.sudo()
        agora = fields.Datetime.now()
        outras = [linha for linha in (registro.motivo_pendencia or "").split("\n")
                  if linha and not linha.startswith(ALERTA_PREFIXO)]
        vals = {"termo_alerta": False, "parado_avisado_em": False, "enviada_em": agora,
                "escalada_em": False, "atrasada": False,
                "motivo_pendencia": "\n".join(outras) or False}
        conferir = registro.dependente_ids.filtered(lambda l: l.situacao == "conferencia")
        voltar = bool(registro._gz_termos_a_assinar() and not conferir)
        if voltar:
            vals.update(estado="aguardando_assinatura", prazo_em=False)
        registro.write(vals)
        registro.message_post(body=html_escape(nota), message_type="notification",
                              subtype_xmlid="mail.mt_note",
                              author_id=self.env.context.get("gz_autor_id")
                              or self.env.ref("base.partner_root").id)
        if voltar:
            registro.activity_ids.action_feedback(feedback=nota)
        return True

    def _gz_termo_para_assinar(self):
        """O termo que a pessoa assina agora (o mais novo aguardando)."""
        self.ensure_one()
        return self._gz_termos().filtered(
            lambda c: c.estado != "assinado" and c.request_id and c.request_id.state == "enviado"
        ).sorted("id", reverse=True)[:1]

    # ── Salvar as alterações ──────────────────────────────────────────
    def _gz_salvar_edicao(self, dependentes, titular=None, aceite=False, autor=None,
                          sem_email_motivo=None, celular=None):
        """Aplica as alterações do associado ao pedido em andamento.

        `dependentes`: a lista COMPLETA como a pessoa quer que fique; cada
        item traz o `id` da linha (já no pedido) ou nenhum (novo). Quem não
        vier na lista sai do pedido. `titular`: os dados do titular (só no
        cadastro novo), ou None para não mexer.

        FP1 (gancho H6 da Gestão de Contratos), parâmetros SÓ do servidor (nenhuma rota da
        página os repassa): `autor` (res.users) — a correção é da RECEPÇÃO, a pedido da pessoa:
        a nota diz "Corrigido na recepção por X" com X como autor, o aceite do associado não é
        gravado (ele aceita ao assinar) e a mensagem é a "Pedido corrigido pela recepção" (H7);
        `sem_email_motivo` — o "Não tem e-mail" do titular (H3, A8). Sem eles, como sempre.

        Obra 0811 (O7 do dono, 08/11 22:22: "antes da assinatura a edição é liberada"): `celular`
        (só com `autor`) — o celular novo do pré-cadastro; o e-mail novo vem em `titular["email"]`,
        como sempre. Regras em `_gz_contato_da_correcao`."""
        self.ensure_one()
        registro = self.sudo()
        self.env.cr.execute("SELECT id FROM gz_clinica_adesao WHERE id = %s FOR UPDATE",
                            (registro.id,))
        registro.invalidate_recordset(["estado"])
        if registro.estado not in ESTADOS_ABERTOS:
            raise UserError(_("Este pedido já foi conferido e não pode mais ser alterado. "
                              "Fale com a recepção."))
        if not aceite and not autor:
            raise UserError(_("É preciso aceitar os termos para continuar."))
        dependentes = dependentes if isinstance(dependentes, list) else []
        if len(dependentes) > MAX_DEPENDENTES:
            raise UserError(_("Informe até %s dependentes.") % MAX_DEPENDENTES)
        if registro.tipo != "cadastro" and not dependentes:
            raise UserError(_("Mantenha ao menos um dependente. Para desistir do pedido, "
                              "fale com a recepção."))
        registro._gz_completar_vinculos()
        Linha = self.env["gz.clinica.adesao.dependente"].sudo()
        atuais = registro.dependente_ids.filtered(lambda l: l.situacao in LINHAS_DO_PEDIDO)
        pedidos, vistos = [], set()
        # FN1 (2110b): a regra do site para a lista, a MESMA do envio (filiação da unidade do
        # pedido, FL1; CPF obrigatório, válido, diferente do titular e sem repetir). A lista vem
        # COMPLETA: o dependente antigo sem CPF passa a pedir o CPF quando a alteração é enviada.
        for dados, vals in registro._gz_validar_dependentes_do_site(dependentes):
            linha = Linha.browse()
            if dados.get("id"):
                try:
                    linha = atuais.filtered(lambda l, i=int(dados["id"]): l.id == i)
                except (TypeError, ValueError):
                    linha = Linha.browse()
                if not linha or linha.id in vistos:
                    raise UserError(_("O pedido mudou nesta página. Recarregue e tente de novo."))
                vistos.add(linha.id)
            if linha and not vals.get("foto"):
                vals.pop("foto")                      # sem foto nova: fica a que estava
            pedidos.append((linha, vals))
        vals_titular = {}
        if titular and registro.tipo == "cadastro":
            novos_vals = registro._gz_validar_titular(
                titular, documentos_depois=True, sem_email_motivo=sem_email_motivo,
                canal=CANAL_EQUIPE if autor else CANAL_PAGINA)
            novos_vals.pop("documentos_pendentes", None)   # recalculado ao gravar
            vals_titular = {k: v for k, v in novos_vals.items() if registro[k] != v
                            and not (k in dict(registro.FOTOS) and not v)}
        # Obra 0811 (O7): o celular e o e-mail do pedido — antes da assinatura, pela recepção.
        contato = registro._gz_contato_da_correcao(vals_titular, celular, autor)

        removidos = atuais.filtered(lambda l: l.id not in vistos)
        alterados = [(l, v) for l, v in pedidos if l and l._gz_mudou(v)]
        novos = [v for l, v in pedidos if not l]
        if not (removidos or alterados or novos or vals_titular or contato):
            return {"mudou": False}

        resumo = []
        # 1. Quem saiu: sai também da família (nunca chegou a ser ativado).
        for linha in removidos:
            linha._gz_descartar(
                _("Removido na recepção por %(u)s em %(q)s.") % {
                    "u": autor.name, "q": registro._gz_agora_txt()} if autor else
                _("Removido pelo associado em %s.") % registro._gz_agora_txt())
            resumo.append(_("removeu %s") % linha.nome)
        # 2. Correções.
        para_ligar = Linha.browse()
        for linha, vals in alterados:
            mudou = [registro._gz_rotulo_campo(c) for c in CAMPOS_DEPENDENTE
                     if c in vals and linha._gz_valor(c) != vals[c]] + (
                [_("foto")] if vals.get("foto") else [])
            resumo.append(_("corrigiu %(n)s (%(c)s)") % {"n": vals["nome"], "c": ", ".join(mudou)})
            if linha.situacao == "aguardando" and linha.vinculo_id:
                linha._gz_corrigir(vals)
                if linha.situacao == "aguardando":
                    continue
            else:
                linha.write(dict(vals, situacao="novo", motivo=False))
            para_ligar |= linha
        # 3. Os dados do titular (cadastro novo).
        if vals_titular:
            resumo.append(_("corrigiu os dados do titular (%s)") % ", ".join(
                registro._gz_rotulo_campo(c) for c in vals_titular
                # o tipo do arquivo (imagem ou PDF, 2010c) acompanha a foto: não é um dado a mais
                if c not in registro.TIPO_DO_ARQUIVO.values()))
            registro._gz_corrigir_titular(vals_titular)
        # 3b. Obra 0811 (O7): o contato corrigido pela recepção — o celular novo (o contato
        # nascido no pedido acompanha) e, com ele ou com o e-mail novo, os links e os códigos do
        # contato anterior deixam de valer. O termo é refeito no passo 5 e vai ao contato novo.
        if contato.get("celular"):
            registro.write({"celular": contato["celular"], "celular_novo_pendente": False,
                            "celular_confirmado_wa": False, "celular_nao_confirmado": False})
            if registro.titular_criado and registro.titular_id.gz_cadastro_pendente:
                registro.titular_id.write({"phone": registro._gz_celular_formatado()})
            resumo.append(_("corrigiu o celular"))
        if contato and autor:
            registro._gz_revogar_credenciais(_("contato corrigido na recepção por %s") % autor.name)
        # 4. Quem entrou, e quem saiu da conferência com o dado corrigido.
        for vals in novos:
            para_ligar |= Linha.create(dict(vals, adesao_id=registro.id))
            resumo.append(_("incluiu %s") % vals["nome"])
        _vinculos, motivos = registro._gz_ligar_linhas(para_ligar) if para_ligar else (None, [])

        # 5. Os termos: o não assinado é refeito; o assinado ganha complemento.
        # Com termo recusado ou vencido, o termo da alteração nasce mesmo com o envio automático
        # desligado (é o termo novo); se nascer, o alerta some.
        erro_termo = registro._gz_refazer_termos(forcar=bool(registro.termo_alerta))
        alerta = registro.termo_alerta if registro._gz_termo_com_problema()[1] else False
        conferir = registro.dependente_ids.filtered(lambda l: l.situacao == "conferencia")
        pendentes = registro._gz_termos().filtered(lambda c: c.estado != "assinado")
        estado = "aguardando_assinatura" if pendentes and not conferir and not erro_termo \
            and not alerta else "pendente"
        agora = fields.Datetime.now()
        if autor:
            cabeca = _("Corrigido na recepção por %(u)s em %(q)s: %(r)s.") % {
                "u": autor.name, "q": registro._gz_agora_txt(), "r": "; ".join(resumo)}
        else:
            cabeca = _("Alterado pelo associado em %(q)s: %(r)s.") % {
                "q": registro._gz_agora_txt(), "r": "; ".join(resumo)}
        linhas_alerta = [linha for linha in (registro.motivo_pendencia or "").split("\n")
                         if alerta and linha.startswith(ALERTA_PREFIXO)]
        linhas_motivo = linhas_alerta + [cabeca] + [l.motivo for l in conferir if l.motivo] + (
            [erro_termo] if erro_termo else [])
        valores = {
            "estado": estado, "enviada_em": agora, "aceite_em": agora, "alterada_em": agora,
            "alteracoes": registro.alteracoes + 1, "escalada_em": False, "atrasada": False,
            "parado_avisado_em": False, "termo_alerta": alerta,
            "motivo_pendencia": "\n".join(dict.fromkeys(m for m in linhas_motivo if m)),
        }
        if autor:
            valores.pop("aceite_em")          # o aceite é do associado, ao assinar (H6)
        registro.write(valores)
        if autor:
            registro.message_post(body=html_escape(cabeca), message_type="comment",
                                  subtype_xmlid="mail.mt_note", author_id=autor.partner_id.id)
            registro._gz_registrar_sem_email()
        else:
            registro.message_post(body=html_escape(cabeca), message_type="notification",
                                  subtype_xmlid="mail.mt_note",
                                  author_id=self.env.ref("base.partner_root").id)
        if estado == "aguardando_assinatura":
            # Volta a esperar a assinatura: a conferência de antes perdeu o
            # objeto. A nova nasce quando o termo for assinado.
            registro.activity_ids.action_feedback(
                feedback=_("Pedido corrigido na recepção por %s: aguardando a nova "
                           "assinatura.") % autor.name if autor else
                _("Pedido alterado pelo associado: aguardando a nova assinatura."))
            registro.prazo_em = False
        if autor:
            registro.with_context(gz_corrigida_recepcao=MARCA,
                                  gz_corrigida_por=autor.name)._gz_avisar_envio()
        else:
            registro.with_context(gz_alterada=MARCA)._gz_avisar_envio()
        # A alteração é um fato novo para o associado: "recebido" (há termo a assinar) ou "em
        # aprovação", pela fila, com o link pessoal (o de antes continua valendo). Corrigida na
        # recepção (H6/H7): "Pedido corrigido pela recepção", com o que mudou.
        if registro._gz_troca_a_confirmar():
            registro._gz_avisar("troca_celular", chave="troca_celular:alt:%s" % registro.alteracoes)
        elif autor:
            registro._gz_avisar("corrigido_recepcao",
                                chave="corrigido_recepcao:alt:%s" % registro.alteracoes,
                                contexto={"campos": "; ".join(resumo)[:300]})
        elif registro._gz_termos_a_assinar():
            registro._gz_avisar("recebido", chave="recebido:alt:%s" % registro.alteracoes)
        else:
            registro._gz_avisar("em_aprovacao", chave="em_aprovacao:alt:%s" % registro.alteracoes)
        linhas = registro.dependente_ids
        return {
            "mudou": True, "estado": registro.estado, "cadastro": registro.tipo == "cadastro",
            "assinar": bool(registro._gz_termo_para_assinar()),
            "pedido": registro._gz_situacao_publica(detalhe=True),
            "incluidos": [(l.nome or "").split()[0] for l in linhas if l.situacao == "aguardando"],
            "conferencia": [(l.nome or "").split()[0] for l in linhas if l.situacao == "conferencia"],
            "motivos": motivos,
        }

    def _gz_completar_vinculos(self):
        """Pedidos enviados antes de 10/10/2026: a linha não guardava o
        vínculo criado. Acha pelo cadastro da pessoa."""
        for linha in self.sudo().dependente_ids.filtered(
                lambda l: l.situacao == "aguardando" and l.partner_id and not l.vinculo_id):
            vinculo = linha.adesao_id.vinculo_ids.filtered(lambda v, p=linha.partner_id: v.paciente_id == p)[:1]
            if vinculo:
                linha.vinculo_id = vinculo

    def _gz_agora_txt(self):
        """Agora, na hora da UNIDADE (A19: o associado na página é o usuário público, sem fuso)."""
        return self._gz_hora_local(fields.Datetime.now())

    def _gz_rotulo_campo(self, campo):
        Linha = self.env["gz.clinica.adesao.dependente"]
        if campo in Linha._fields:
            return Linha._fields[campo].string.lower()
        if campo in self._fields:
            return self._fields[campo].string.lower()
        return campo

    def _gz_contato_da_correcao(self, vals_titular, celular=None, autor=None, simular=False):
        """Obra 0811 (O7 do dono, 08/11 22:22): o que a correção muda no CONTATO do pedido —
        {"celular": "<11 dígitos>", "email": "<e-mail>"}, só o que muda de fato (o mesmo número
        noutro formato não muda) — ou {} — e as recusas (`UserError`):

        * pedido com termo ASSINADO — ou que o titular já assinou e espera a assinatura da
          empresa (`empresa_assina`; `_gz_titular_ja_assinou`): "Depois de assinado, o celular e
          o e-mail só mudam pelo Atualizar contato, com a pessoa presente." (vale também para o
          associado no site);
        * pedido de INCLUSÃO: o contato é o do cadastro de quem já é titular (protegido) — só pelo
          "Atualizar contato";
        * celular de alguém da equipe e e-mail de usuário do sistema, ativo ou não, que não é a
          pessoa (as regras únicas do núcleo, `_gz_celular_conferir` e `_gz_email_conferir`).
        Celular de outro contato da base (compartilhado, Q3): segue, com o aviso na conferência.
        `celular` só com `autor` (a recepção; a página nunca o manda); vazio ou só espaços é "não
        mudou" (o celular não se apaga). O e-mail novo vem em `vals_titular["t_email"]` (a correção
        do cadastro novo, `_gz_validar_titular`); `vals_titular` pode vir None.

        V4-ADESAO, ENG-04 (conselho V3): é a regra ÚNICA do O7 — a prévia da área chama esta mesma
        função com `simular=True`: as mesmas recusas e o mesmo resultado, sem efeito nenhum (o aviso
        do celular compartilhado não vai aos alertas do pedido; ele só entra quando a correção
        grava, com `simular=False`)."""
        self.ensure_one()
        registro = self.sudo()
        vals_titular = vals_titular or {}
        if isinstance(celular, str) and not celular.strip():
            celular = None
        if celular is not None and not autor:
            raise ValueError("O celular do pedido só é corrigido pela recepção (autor).")
        muda = {}
        if celular is not None:
            fone = registro._gz_celular_valido(celular)
            if chave_celular(fone) != chave_celular(registro.celular or ""):
                muda["celular"] = fone
        if "t_email" in vals_titular and email_normalizado(vals_titular["t_email"]) \
                != email_normalizado(registro.t_email):
            muda["email"] = vals_titular["t_email"] or ""
        if not muda:
            return muda
        if registro._gz_titular_ja_assinou():
            raise UserError(_(TEXTO_CONTATO_DEPOIS_DE_ASSINADO))
        if muda.get("email"):
            # a regra do núcleo (revisão do N2b, Menor 5): usuário do sistema, ativo ou não
            registro._gz_conferir_email_digitado(
                muda["email"], canal=CANAL_EQUIPE if autor else CANAL_PAGINA)
        if not autor:
            return muda                 # o associado, no site, antes de assinar: como sempre
        if registro.tipo != "cadastro":
            raise UserError(_("O celular e o e-mail de quem já é titular só mudam pelo "
                              "\"Atualizar contato\", com a pessoa presente."))
        if muda.get("celular"):
            registro._gz_conferir_celular_digitado(muda["celular"], publico=False,
                                                   alertar=not simular)
        return muda

    def _gz_titular_ja_assinou(self):
        """Algum termo deste pedido já tem a assinatura do titular? O termo assinado — ou o que
        segue "em assinatura" porque a empresa também assina (`empresa_assina`) e o titular já
        assinou (revisão do N2b, Menor 10: nessa janela, a correção refazia um termo assinado).
        O titular é o CONTRATANTE do termo (`_gz_contratante`, da ponte; sem parte contratante, o
        titular do pedido): o representante da empresa e o interveniente, que também assinam e
        podem assinar antes na ordem paralela, não contam (re-revisão, Menor 5)."""
        self.ensure_one()
        registro = self.sudo()
        if registro._gz_termos_todos().filtered(lambda c: c.estado == "assinado"):
            return True
        for termo in registro._gz_termos():
            contratante = termo._gz_contratante() or registro.titular_id
            if contratante and termo.request_id.signatario_ids.filtered(
                    lambda s, c=contratante: s.state == "assinado" and s.partner_id == c):
                return True
        return False

    def _gz_corrigir_titular(self, vals):
        """Correção dos dados do titular no cadastro novo. O contato nascido
        no pedido (pendente) acompanha; o de um paciente que já existia só
        recebe os dados na aprovação, como no envio."""
        self.ensure_one()
        registro = self.sudo()
        no_termo = set(CAMPOS_DO_TERMO) & set(vals)
        if no_termo and registro._gz_termo_adesao_assinado():
            vals = dict(vals, titular_assinar_de_novo=True)
        registro.write(vals)
        faltam = registro._gz_faltam_documentos()
        registro.documentos_pendentes = bool(faltam)
        if registro.titular_criado and registro.titular_id.gz_cadastro_pendente:
            contato = dict(registro._gz_dados_do_contato(), name=registro.t_nome)
            contato.pop("phone", None)                # o celular é o confirmado por código
            # A selfie NUNCA vira a foto do contato (LGPD R3, 15/10/2026): serve só à
            # conferência; como foto, ia para listas, chatter e e-mails de todo usuário interno.
            registro.titular_id.write(contato)
        if "t_uc" in vals and registro.titular_vinculo_id:
            familia = registro.titular_vinculo_id | registro.vinculo_ids.filtered("aguardando_aprovacao")
            familia.with_context(gz_transferencia=MARCA).write({"numero_identificacao": registro.t_uc})
        registro._gz_alertas_do_cadastro()
        if faltam:
            registro._gz_alertar(_("Documentos pendentes: a pessoa vai enviar depois. Use \"Pedir "
                                   "documento\" para mandar o link pelo WhatsApp."))

    def _gz_termo_adesao_assinado(self):
        self.ensure_one()
        if self.tipo != "cadastro" or not self.titular_vinculo_id:
            return False
        return bool(self._gz_termos().filtered(
            lambda c: c.estado == "assinado" and c.vinculo_id == self.titular_vinculo_id
            and c._gz_eh_adesao()))

    def _gz_adesao_do_titular_a_refazer(self):
        """FP1 (H4): pedido de INCLUSÃO cujo termo era a adesão do titular (junção), que saiu do
        pedido (cancelado, recusado, vencido) sem nenhuma adesão do titular assinada nem viva —
        no pedido ou fora dele. Aí a adesão tem de nascer de novo junto com a inclusão."""
        self.ensure_one()
        registro = self.sudo()
        vinculo = registro.titular_vinculo_id
        if registro.tipo != "inclusao" or not vinculo:
            return False
        do_titular = (registro.termo_ids | registro.contrato_id).filtered(
            lambda c: c.vinculo_id == vinculo and c._gz_eh_adesao())
        if not do_titular:
            return False
        vencido = (lambda c: c.estado not in TERMO_FORA + ("assinado",)
                   and c.request_id.state == "vencido")
        vivas = self.env["gz.contrato"].sudo().search([
            ("vinculo_id", "=", vinculo.id),
            ("estado", "not in", TERMO_FORA)]).filtered(
            lambda c: c._gz_eh_adesao() and not vencido(c))
        return not vivas

    def _gz_refazer_termos(self, forcar=False):
        """Cancela os termos do pedido ainda não assinados e gera o termo de
        quem precisa assinar: todos (nada assinado ainda) ou só o que mudou
        depois da assinatura. Devolve o motivo, se o termo não pôde nascer.

        `forcar` (termo novo depois de recusado ou vencido): gera mesmo com o envio automático
        do termo desligado — o recusado não conta como termo do pedido, e sem isto nada
        nasceria."""
        self.ensure_one()
        registro = self.sudo()
        if registro._gz_troca_a_confirmar():
            # 1710c (C1-1): a alteração da inclusão com troca de celular não confirmada não gera
            # termo — ele nasce na confirmação da troca ("Troca de celular confirmada").
            return False
        Contrato = self.env["gz.contrato"].sudo()
        ja_tinha = registro._gz_termos()
        for contrato in ja_tinha.filtered(lambda c: c.estado != "assinado"):
            # Só o termo que é DESTE pedido: um termo da família que nasceu
            # por outro caminho e recebeu estes dependentes fica como está.
            if contrato.dependente_vinculo_ids - registro.vinculo_ids:
                continue
            if contrato.vinculo_id != registro.titular_vinculo_id:
                continue
            try:
                with self.env.cr.savepoint():
                    contrato.envio_pendente = False
                    contrato.action_cancelar()
            except Exception:  # noqa: BLE001
                _logger.exception("GZ autoatendimento: termo %s não cancelado", contrato.name)
        assinados = registro._gz_termos().filtered(lambda c: c.estado == "assinado")
        cobertos = assinados.mapped("dependente_vinculo_ids")
        aguardando = registro.dependente_ids.filtered(
            lambda l: l.situacao == "aguardando" and l.vinculo_id)
        precisam = aguardando.filtered(
            lambda l: l.assinar_de_novo or l.vinculo_id not in cobertos).mapped("vinculo_id")
        titular_precisa = registro.tipo == "cadastro" and (
            registro.titular_assinar_de_novo or not registro._gz_termo_adesao_assinado())
        # FP1 (gancho H4; Ce3-M1): na INCLUSÃO, o termo do pedido pode ser a ADESÃO do titular
        # (os dependentes entraram no termo de adesão da família ainda na fila, a junção de
        # `_gz_termo_criar`). Cancelado, recusado ou vencido esse termo, refazer só a inclusão
        # apagava a adesão que o titular nunca assinou: ela nasce de novo, com os dependentes.
        titular_precisa = titular_precisa or registro._gz_adesao_do_titular_a_refazer()
        if not precisam and not titular_precisa:
            return False
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_contrato")
        ultimo = self.env.cr.fetchone()[0]
        # Forçado quando o pedido já estava no fluxo de termos (ou é cadastro):
        # a família que assinou precisa assinar o complemento.
        forcar = forcar or registro.tipo == "cadastro" or bool(ja_tinha)
        empresa = registro.convenio_id.convenio_company_id or self.env.company
        if titular_precisa and registro.titular_vinculo_id:
            with self.env.cr.savepoint():
                registro.titular_vinculo_id.with_company(empresa)._gz_termo_novo("adesao", forcar=True)
        if precisam:
            with self.env.cr.savepoint():
                precisam._gz_termo_novo("inclusao", forcar=forcar)
        # FR4 (auditoria funcional do r3, S.3-1): o OU é EXPLÍCITO. Antes, `["|", "&", A, B] +
        # [C, D]` era lido como `((A e B) ou C) e D`: sem dependente a refazer (o pedido "Só
        # titular"), D (`dependente in []`) era falso e o termo novo do titular, criado, não era
        # achado — a correção da área desfazia tudo e o "Gerar novo termo" dizia que nada nasceu.
        dos_dependentes = Domain("estado", "not in", ("cancelado", "recusado", "assinado")) \
            & Domain("dependente_vinculo_ids", "in", precisam.ids) if precisam else Domain.FALSE
        do_titular = Domain("id", ">", ultimo) \
            & Domain("vinculo_id", "=", registro.titular_vinculo_id.id) \
            if titular_precisa and registro.titular_vinculo_id else Domain.FALSE
        novos = Contrato.search(dos_dependentes | do_titular, order="id")
        if not novos:
            return _("O termo não foi gerado (confira o modelo do termo de adesão e de "
                     "inclusão nas configurações): confira e aprove.")
        registro.write({"termo_ids": [(4, c.id) for c in ja_tinha | novos],
                        "contrato_id": novos[-1:].id, "termo_enviado_unidade_em": False})
        for contrato in novos.filtered("envio_pendente"):
            registro._gz_canal_da_assinatura(contrato)       # ao celular CONFIRMADO
            # O pedido no contexto: a entrega do link é dele (`_gz_sign_entrega_propria`).
            contrato.with_context(gz_adesao_id=registro.id)._gz_termo_enviar_agora()
        return False

    def _gz_marcar_assinados(self, contratos):
        super()._gz_marcar_assinados(contratos)
        if self.titular_assinar_de_novo and contratos.filtered(
                lambda c: c.vinculo_id == self.titular_vinculo_id and c._gz_eh_adesao()):
            self.sudo().titular_assinar_de_novo = False

    # ── Pedido parado sem assinatura ──────────────────────────────────
    @api.model
    def _cron_parados(self, limite=100):
        """Termo sem assinatura há `gz_adesao_parado_dias` dias (da unidade; 0 desliga): a equipe
        fica sabendo, uma vez por espera — notificação, tarefa e WhatsApp pela fila
        (`resp_parado`) —, em vez de o pedido ficar esquecido. Nada é cancelado sozinho.
        Por unidade, no máximo `limite` pedidos por rodada, cada um isolado (savepoint)."""
        agora = fields.Datetime.now()
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
        raiz = self.env.ref("base.partner_root").id
        feitos = 0
        esperando = [("estado", "=", "aguardando_assinatura"), ("parado_avisado_em", "=", False)]
        # As unidades com termo esperando (agrupado: nenhuma fica de fora por um corte).
        for (empresa,) in self.sudo()._read_group(esperando + [("company_id", "!=", False)],
                                                  ["company_id"]):
            dias = empresa.gz_adesao_parado_dias
            if dias <= 0 or feitos >= limite:
                continue
            parados = self.sudo().search([
                ("company_id", "=", empresa.id), ("enviada_em", "<", agora - timedelta(days=dias)),
            ] + esperando, order="enviada_em", limit=limite - feitos)
            for rec in parados:
                feitos += 1
                try:
                    with self.env.cr.savepoint():
                        rec._gz_avisar_parado(agora, tipo, raiz)
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: aviso de termo parado de %s falhou",
                                      rec.name)
        return True

    def _gz_avisar_parado(self, agora, tipo, raiz):
        self.ensure_one()
        r = self._gz_resumo()
        dias = (agora - self.enviada_em).days
        texto = _("Pedido de %(t)s (%(c)s) com o termo SEM assinatura há %(d)s dia(s). Ligue "
                  "para a família, reenvie o termo ou encerre o pedido.") % {
                      "t": r["titular"], "c": r["convenio"], "d": dias}
        self.parado_avisado_em = agora
        responsaveis = self._gz_empresa()._gz_adesao_responsaveis()
        self.message_post(body=html_escape(texto), subject=_("Termo sem assinatura"),
                          message_type="notification", subtype_xmlid="mail.mt_comment",
                          partner_ids=responsaveis.partner_id.ids, author_id=raiz)
        for usuario in responsaveis:
            if not self.activity_ids.filtered(lambda a, u=usuario: a.user_id == u):
                self.activity_schedule(
                    activity_type_id=tipo.id if tipo else False,
                    summary=_("Termo sem assinatura: %s") % r["titular"],
                    note=html_escape(texto), user_id=usuario.id,
                    date_deadline=self._gz_empresa()._gz_hoje())
        # O WhatsApp à equipe pela fila (janela local, repetição, falha registrada); um por espera.
        self._gz_avisar("resp_parado", chave="resp_parado:%s" % fields.Datetime.to_string(
            self.enviada_em), destinatario="responsavel")


class GzClinicaAdesaoDependenteEdicao(models.Model):
    _inherit = "gz.clinica.adesao.dependente"

    def _gz_valor(self, campo):
        valor = self[campo]
        if campo == "cpf":
            return so_digitos(valor) or False
        return valor or False

    def _gz_mudou(self, vals):
        self.ensure_one()
        if vals.get("foto"):
            return True
        return any(c in vals and self._gz_valor(c) != (vals[c] or False) for c in CAMPOS_DEPENDENTE)

    def _gz_para_pagina(self):
        self.ensure_one()
        digitos = so_digitos(self.cpf)
        return {
            "id": self.id, "nome": self.nome or "",
            "data_nascimento": self.data_nascimento and str(self.data_nascimento) or "",
            "cpf": "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
            if len(digitos) == 11 else "",
            "sexo": self.sexo or "", "parentesco": self.parentesco or "filho",
            # Só depois do código (`_gz_info_edicao`), como o CPF e o nascimento.
            "nome_mae": self.nome_mae or "", "nome_pai": self.nome_pai or "",
            "situacao": self.situacao,
            "situacao_rotulo": dict(self._fields["situacao"].selection)[self.situacao],
            "motivo": self.motivo or "" if self.situacao == "conferencia" else "",
            "foto": bool(self.foto),
        }

    def _gz_soltar_vinculo(self):
        """Desfaz o que a inclusão criou para esta linha: o vínculo deixa de
        aguardar (fica inativo, no histórico), o cadastro criado é arquivado
        SEM o CPF (senão o CPF ficaria preso num cadastro arquivado) e a
        indicação registrada é cancelada."""
        for linha in self.sudo():
            if linha.vinculo_id:
                # O vínculo fica em "Vínculos criados" (histórico); sem
                # aguardar, a aprovação não o ativa e o plano não o conta.
                linha.vinculo_id.write({"aguardando_aprovacao": False})
            pessoa = linha.partner_id
            if pessoa and not pessoa.gz_familia_count:
                self.env["gz.clinica.indicacao"].sudo().search(
                    [("indicado_id", "=", pessoa.id), ("estado", "=", "registrada")]
                ).write({"estado": "cancelada"})
                pessoa.write({"vat": False, "active": False})
            linha.write({"vinculo_id": False, "partner_id": False})

    def _gz_descartar(self, motivo):
        self._gz_soltar_vinculo()
        self.write({"situacao": "removido", "motivo": motivo, "assinar_de_novo": False})

    def _gz_corrigir(self, vals):
        """Corrige a linha que já está na família (aguardando aprovação). O
        cadastro criado acompanha; o CPF que agora bate com outro paciente
        tira a linha da família e a manda para a conferência."""
        self.ensure_one()
        linha = self.sudo()
        assinada = linha.vinculo_id in linha.adesao_id._gz_termos().filtered(
            lambda c: c.estado == "assinado").mapped("dependente_vinculo_ids")
        linha.write(dict(vals, assinar_de_novo=linha.assinar_de_novo or assinada))
        if linha._gz_ja_cadastrado():
            linha._gz_soltar_vinculo()
            linha.write({"situacao": "conferencia", "assinar_de_novo": False, "motivo": _(
                "Já existe um paciente com este CPF: a recepção confere antes de ligar "
                "à família.")})
            return
        pessoa = linha._gz_pessoa()
        contato = {"name": pessoa["nome"], "vat": pessoa["cpf"] or False,
                   "data_nascimento": pessoa["data_nascimento"], "sexo": pessoa["sexo"] or False,
                   # O cadastro que ESTA linha criou (aguardando a aprovação): a filiação acompanha.
                   "gz_nome_mae": pessoa["nome_mae"], "gz_nome_pai": pessoa["nome_pai"]}
        if vals.get("foto"):
            contato["image_1920"] = pessoa["foto"]
        linha.partner_id.write(contato)


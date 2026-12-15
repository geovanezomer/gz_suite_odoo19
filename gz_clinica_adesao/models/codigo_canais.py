# -*- coding: utf-8 -*-
"""O código do autoatendimento pelos DOIS canais (FW2, 22/10/2026).

Decisões do dono (fechadas; `notas_fw2.md`):

* **o código vai SEMPRE pelos dois canais, o MESMO código** — o e-mail PRIMEIRO e NA HORA (envio
  imediato pelo servidor de e-mail, espera curta; se falhar, registra e cai para a fila normal) e
  depois o WhatsApp (espera curta e o disjuntor do Whats MKT). Vale para o código do pedido (a
  identificação na página: CPF → celular e e-mail → código), o de ver/alterar e assinar
  (`_gz_enviar_codigo_edicao`, o "código novo" depois do Corrigir/Devolver da Gestão de Contratos),
  a troca de celular e os reenvios. As peças comuns são do `gz_sign`
  (`gz.sign.codigo.canal`); aqui fica o que é do pedido;
* **a tela diz o que aconteceu** (`codigo_aviso`): os dois saíram, só o e-mail (o texto do dono
  para o WhatsApp indisponível), só o WhatsApp, ou nada — "Tentar de novo", sem perder o que foi
  digitado. A recepção vê o mesmo aviso (`codigo_aviso_equipe`) quando acompanha o pedido;
* **teto contra bombardeio**: por pedido (`CODIGO_ENVIOS`), por CPF, por conexão (IP) e por e-mail
  de destino — contados no registro dos envios (`gz.clinica.adesao.codigo`), que também guarda o
  resultado de cada canal;
* **a prova**: o resultado de cada canal vai para a evidência da assinatura (`gz_sign`), com
  celular e e-mail mascarados. WhatsApp que não aceitou o envio do código confirmado → o celular
  NÃO conta como confirmado (`celular_nao_confirmado`, o selo da conferência).

**Para onde vai o código quando o CPF JÁ tem cadastro (FW2b, FW2-M1, conselho opção a).** SÓ aos
canais DO CADASTRO: o WhatsApp do celular cadastrado e o e-mail cadastrado, se houver — nunca a um
e-mail digitado agora (quem só sabe o CPF digitava o próprio e-mail, recebia o mesmo código e
assinava no nome do titular, com a prova dizendo "WhatsApp e e-mail"). Cadastro sem e-mail: só o
WhatsApp do cadastro; ele falhou → "Não conseguimos enviar o código agora. Procure a recepção…"
(sem dizer nada do cadastro). O e-mail digitado continua sendo o do pedido (`t_email`), conferido
na aprovação, e só entra no cadastro na aprovação (onde o cadastro estava vazio). A troca de
celular (1710c: "Não tenho mais esse número", o cadastro sem celular) segue como antes da FW2: o
código vai só ao celular informado, que prova só o próprio número — sem o e-mail (nem o digitado,
nem o do cadastro, para a prova não dizer que um canal do cadastro foi usado), e o termo só sai
depois que a equipe confirma a troca. CPF novo (sem cadastro): o celular e o e-mail digitados.
E-mail de um usuário do sistema (equipe interna ou da Gestão de Contratos) que não é a própria
pessoa nunca recebe o código.
"""
import logging
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.codigo_dois_canais import usuarios_do_email
from odoo.addons.gz_clinica.models.contato import chave_celular
from odoo.addons.gz_sign.models.gz_sign_codigo_canais import (
    NENHUM, SO_EMAIL, WA_SEM_WHATSAPP, WA_TESTE)

from .adesao import so_digitos
from .cadastro import EMAIL_MAX, EMAIL_RE

_logger = logging.getLogger(__name__)

#: dois pedidos de código com o mesmo destino em menos que isto = o mesmo envio (duas abas, o
#: duplo clique, o "Reenviar" em seguida): devolve o aviso do que acabou de sair, sem mandar outro
CODIGO_INTERVALO_S = 30
#: tetos (padrões; "gz_adesao.limite_<chave>" nas Configurações → Limites contra abuso)
LIMITE_CODIGO_EMAIL_DIA = 6     # códigos para o MESMO e-mail em 24 h
LIMITE_CODIGO_IP_HORA = 20      # pedidos de código da mesma conexão em 1 h
LIMITE_CPF_DIA = 6              # o mesmo da página (códigos ao mesmo CPF em 24 h)
#: o registro dos envios fica este tanto (só serve aos tetos e à conferência)
REGISTRO_DIAS = 30


def email_normalizado(valor):
    """O e-mail como é comparado (sem espaços, minúsculo), ou "" quando não é um e-mail."""
    email = (valor or "").strip()
    if not email or len(email) > EMAIL_MAX or not EMAIL_RE.fullmatch(email):
        return ""
    return email.lower()


class GzClinicaAdesaoCodigo(models.Model):
    """Um envio de código do autoatendimento: para onde e o que cada canal respondeu."""
    _name = "gz.clinica.adesao.codigo"
    _description = "Autoatendimento: envio de código (e-mail e WhatsApp)"
    _order = "id desc"
    _rec_name = "data"

    data = fields.Datetime("Quando", default=fields.Datetime.now, readonly=True, index=True)
    adesao_id = fields.Many2one("gz.clinica.adesao", "Pedido", readonly=True, index=True,
                                ondelete="set null")
    company_id = fields.Many2one("res.company", "Unidade", readonly=True, index=True)
    momento = fields.Selection([("codigo", "Identificação"), ("edicao", "Ver, alterar, assinar")],
                               "Para", readonly=True)
    cpf = fields.Char("CPF", readonly=True, index=True)
    ip = fields.Char("Conexão (IP)", readonly=True, index=True)
    email = fields.Char("E-mail de destino", readonly=True, index=True,
                        groups="base.group_system")
    email_mascarado = fields.Char("E-mail", readonly=True)
    celular_mascarado = fields.Char("Celular", readonly=True)
    situacao = fields.Selection([("ambos", "WhatsApp e e-mail"), ("so_email", "Só o e-mail"),
                                 ("so_whatsapp", "Só o WhatsApp"), ("nenhum", "Nenhum")],
                                "Chegou por", readonly=True)
    whatsapp_ok = fields.Boolean("WhatsApp aceito pelo provedor", readonly=True)
    email_ok = fields.Boolean("E-mail aceito pelo servidor", readonly=True)
    canais = fields.Char("Resultado de cada canal", readonly=True)

    @api.model
    def _gz_limpar(self, dias=REGISTRO_DIAS):
        """Apaga os registros com mais de `dias` (só servem aos tetos e à conferência)."""
        antigos = self.sudo().search([("data", "<", fields.Datetime.now() - timedelta(days=dias))],
                                     limit=5000)
        antigos.unlink()
        return len(antigos)


class GzClinicaAdesaoCanais(models.Model):
    _inherit = "gz.clinica.adesao"

    email_codigo = fields.Char(
        "Código enviado ao e-mail", readonly=True, copy=False, groups="base.group_system",
        help="O e-mail que recebeu o último código (o do cadastro, quando o CPF já tinha um; "
             "senão o informado na página).")
    codigo_enviado_em = fields.Datetime("Último código em", readonly=True, copy=False)
    codigo_destinos = fields.Char(readonly=True, copy=False, groups="base.group_system")
    codigo_situacao = fields.Selection(
        [("ambos", "WhatsApp e e-mail"), ("so_email", "Só o e-mail"),
         ("so_whatsapp", "Só o WhatsApp"), ("nenhum", "Nenhum")],
        "Último código chegou por", readonly=True, copy=False)
    codigo_whatsapp_ok = fields.Boolean("Último código: WhatsApp aceito", readonly=True,
                                        copy=False)
    codigo_email_ok = fields.Boolean("Último código: e-mail aceito", readonly=True, copy=False)
    codigo_canais = fields.Char(
        "Último código: envio", readonly=True, copy=False,
        help="O resultado de cada canal do último código, com o celular e o e-mail mascarados.")
    codigo_aviso = fields.Char(readonly=True, copy=False,
                               help="O aviso que a página mostrou no último código.")
    codigo_aviso_equipe = fields.Char("Último código", readonly=True, copy=False,
                                      help="O aviso do último código, para a recepção.")
    celular_confirmado_wa = fields.Boolean(
        "Celular confirmado pelo WhatsApp", readonly=True, copy=False,
        help="Um código confirmado neste pedido tinha sido aceito pelo WhatsApp para o celular "
             "atual do pedido.")
    celular_nao_confirmado = fields.Boolean(
        "Celular não confirmado", readonly=True, copy=False,
        help="O código confirmado chegou só por e-mail (o WhatsApp não aceitou o envio): o "
             "celular do pedido não foi provado.")
    # A evidência da autenticação deste navegador (o código confirmado agora) — vai ao gz_sign.
    autenticacao_metodo = fields.Char(readonly=True, copy=False)
    autenticacao_email = fields.Char(readonly=True, copy=False)
    autenticacao_canais = fields.Char(readonly=True, copy=False)

    # ── para onde ────────────────────────────────────────────────────
    def _gz_cadastro_do_cpf(self):
        """O contato que JÁ existia com este CPF (o titular da inclusão, ou o cadastro que já
        tinha o CPF), ou vazio."""
        self.ensure_one()
        registro = self.sudo()
        return (registro.titular_vinculo_id.paciente_id or registro.titular_id
                or registro.cadastro_existente_id)

    def _gz_email_destino_codigo(self):
        """O e-mail que recebe o código (ver o topo do arquivo). CPF com cadastro: SÓ o e-mail do
        cadastro, e só quando o código vai também ao celular DO CADASTRO (na troca de celular, ""):
        nunca o digitado (FW2-M1). CPF novo: o do pedido. "" quando não há (ou é de alguém da
        equipe)."""
        self.ensure_one()
        registro = self.sudo()
        cadastro = registro._gz_cadastro_do_cpf()
        if cadastro:
            if so_digitos(registro._gz_celular_destino())[-11:] != so_digitos(cadastro.phone)[-11:]:
                return ""                        # troca de celular: só o celular informado
            email = email_normalizado(cadastro.email)
        else:
            email = email_normalizado(registro.t_email)
        if email and registro._gz_email_de_usuario(email):
            _logger.info("GZ autoatendimento: o pedido %s tem o e-mail de um usuário do sistema; "
                         "o código não vai a ele.", registro.id)
            return ""
        return email

    def _gz_email_de_usuario(self, email):
        """O e-mail é de um usuário do sistema que NÃO é a pessoa do pedido? (a mesma regra do
        celular da R2-M1: ninguém da equipe recebe o código de outra pessoa). A regra do núcleo
        (re-revisão do N2b): `usuarios_do_email` — ativos ou não, por igualdade (no `=ilike`, "%"
        e "_" do e-mail viravam curinga) — contra as pessoas do pedido (`_gz_pessoas_do_pedido`)."""
        self.ensure_one()
        pessoas = self._gz_pessoas_do_pedido()
        return bool(usuarios_do_email(self.env, email).filtered(
            lambda u: u.partner_id not in pessoas))

    def _gz_alertar_email(self):
        """O alerta para a conferência quando o e-mail digitado não é o que recebeu o código (ou o
        cadastro não tinha e-mail)."""
        self.ensure_one()
        registro = self.sudo()
        cadastro = registro._gz_cadastro_do_cpf()
        digitado = email_normalizado(registro.t_email)
        if not cadastro or not digitado:
            return False
        do_cadastro = email_normalizado(cadastro.email)
        if not do_cadastro:
            # Obra 0811 (ENG-CONTATO-4): a aprovação só põe no cadastro o e-mail PROVADO por código
            # (`_gz_prova_do_email`) — este não recebeu código nenhum.
            registro._gz_alertar(self.env._(
                "E-mail informado na página (%s): o cadastro não tinha e-mail — o código NÃO foi "
                "para ele (só para o celular). Ele não entra no cadastro na aprovação: se for da "
                "pessoa, use \"Atualizar contato\", com ela presente.", digitado))
        elif do_cadastro != digitado:
            registro._gz_alertar(self.env._(
                "E-mail informado na página (%(d)s) é diferente do e-mail do cadastro (%(c)s): o "
                "código não foi para o informado.", d=digitado, c=do_cadastro))
        return True

    # ── tetos ────────────────────────────────────────────────────────
    @api.model
    def _gz_limite(self, chave, padrao):
        try:
            valor = int(self.env["ir.config_parameter"].sudo().get_param(
                "gz_adesao.limite_" + chave, padrao))
        except (TypeError, ValueError):
            valor = padrao
        return max(valor, 1)

    def _gz_codigo_tetos(self, email, ip):
        """Recusa (UserError, com a saída) o código que passaria de um teto: por CPF (24 h), por
        e-mail de destino (24 h) e por conexão (1 h; a equipe logada não conta)."""
        self.ensure_one()
        Registro = self.env["gz.clinica.adesao.codigo"].sudo()
        agora = fields.Datetime.now()
        dia, hora = agora - timedelta(hours=24), agora - timedelta(hours=1)
        # 28/10/2026: a recepção liberou novos códigos neste pedido — os tetos de 24 h contam daí
        liberado = self.sudo().codigo_liberado_em
        operador = ">="
        if liberado and liberado >= dia:
            dia, operador = liberado, ">"       # o que saiu ATÉ a liberação não conta
        saiu = [("situacao", "!=", "nenhum")]
        numero = self.sudo()._gz_empresa()._gz_adesao_recepcao()["numero"]
        saida = (self.env._(" ou fale com a recepção: %s.", numero) if numero
                 else self.env._(" ou fale com a recepção."))
        if self.cpf and Registro.search_count([("cpf", "=", self.cpf), ("data", operador, dia)]
                                              + saiu) >= self._gz_limite("cpf_dia", LIMITE_CPF_DIA):
            raise UserError(self.env._("Muitos códigos enviados para este CPF hoje. Tente "
                                       "amanhã") + saida)
        if email and Registro.search_count([("email", "=", email), ("data", operador, dia)] + saiu) \
                >= self._gz_limite("codigo_email_dia", LIMITE_CODIGO_EMAIL_DIA):
            raise UserError(self.env._("Muitos códigos enviados para este e-mail hoje. Tente "
                                       "amanhã") + saida)
        if ip and not self.env.user._is_internal() and Registro.search_count(
                [("ip", "=", ip), ("data", ">=", hora)]) >= self._gz_limite(
                "codigo_ip_hora", LIMITE_CODIGO_IP_HORA):
            raise UserError(self.env._("Muitos códigos pedidos desta conexão na última hora. "
                                       "Tente de novo mais tarde") + saida)
        return True

    # ── o envio ──────────────────────────────────────────────────────
    def _gz_codigo_repetido(self, celular, email):
        """O MESMO destino pediu código há menos de `CODIGO_INTERVALO_S` (duas abas, duplo
        clique): o aviso do que acabou de sair, sem mandar outro. Senão None."""
        self.ensure_one()
        registro = self.sudo()
        chave = "%s|%s" % (so_digitos(celular)[-11:], email or "")
        if registro.codigo_enviado_em and registro.codigo_destinos == chave \
                and registro.codigo_situacao and registro.codigo_situacao != NENHUM \
                and fields.Datetime.now() - registro.codigo_enviado_em < timedelta(
                    seconds=CODIGO_INTERVALO_S):
            return {"situacao": registro.codigo_situacao, "aviso": registro.codigo_aviso,
                    "aviso_equipe": registro.codigo_aviso_equipe, "repetido": True,
                    "whatsapp_ok": registro.codigo_whatsapp_ok,
                    "email_ok": registro.codigo_email_ok, "canais": registro.codigo_canais}
        return None

    def _gz_disparar_codigo(self, celular, texto, origem="pedido", codigo=None, minutos=None,
                            momento="codigo", ip=None):
        """Manda um código (o do pedido e o de ver/alterar, edicao.py) pelos dois canais, na hora:
        o e-mail primeiro, depois o WhatsApp (ver o topo do arquivo). `texto` é a mensagem do
        WhatsApp (o texto do momento da unidade, com o código); `codigo` e `minutos` vão ao
        e-mail. Devolve o resultado (`gz.sign.codigo.canal._gz_resultado`), gravado no pedido
        (`codigo_*`) e no registro dos envios.

        Nada saiu pelos dois: UserError com a frase honesta (e o caminho, quando é o número que
        não tem WhatsApp e não havia e-mail) — a página fica onde estava, com o que foi digitado.

        Finalidade "processo" (D4): quem respondeu SAIR à divulgação continua recebendo o código
        que pediu na tela; modo teste, teto da hora e registro continuam valendo.

        Obra 0811 (N2b): nada sai — nem pelo e-mail — para a pessoa que não recebe mais mensagens
        (falecimento informado) nem para o número marcado como errado pela recepção (item 13):
        a frase neutra de sempre (`_gz_conferir_destino_do_codigo`)."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_conferir_destino_do_codigo(celular)
        Canal = self.env["gz.sign.codigo.canal"]
        email = registro._gz_email_destino_codigo()
        registro._gz_codigo_tetos(email, ip)
        if codigo is None:
            achado = re.search(r"(?<!\d)(\d{6})(?!\d)", texto or "")
            codigo = achado.group(1) if achado else ""
        minutos = minutos or 10
        # 1. o e-mail, primeiro e na hora
        email_res, mail_id = {}, False
        if email:
            modelo = self.env.ref("gz_clinica_adesao.mail_template_codigo",
                                  raise_if_not_found=False)
            if modelo:
                empresa = registro._gz_empresa()
                # o layout (rodapé, telefone) e o remetente são os da UNIDADE do pedido
                mail_id = modelo.sudo().with_company(empresa).with_context(
                    gz_codigo=codigo, gz_minutos=minutos, gz_assunto=Canal._gz_assunto(),
                    lang=registro.titular_id.lang or self.env.lang,
                ).send_mail(registro.id, force_send=False, email_values={
                    "email_to": email, "recipient_ids": [(5, 0, 0)],
                    "email_from": empresa.email_formatted or False})
                email_res = Canal._gz_email_despachar(self.env["mail.mail"].browse(mail_id))
        # 2. o WhatsApp: espera curta e disjuntor (FW1: o código sai também no modo restrito)
        whatsapp_res = Canal._gz_whatsapp_codigo(celular, texto, "gz_clinica_adesao")
        resultado = Canal._gz_resultado(email, email_res, celular, whatsapp_res)
        self.env["gz.clinica.adesao.codigo"].sudo().create({
            "adesao_id": registro.id, "company_id": registro.company_id.id or False,
            "momento": momento, "cpf": registro.cpf or False, "ip": (ip or "")[:64] or False,
            "email": email or False, "email_mascarado": resultado["email_mascarado"] or False,
            "celular_mascarado": resultado["whatsapp_mascarado"] or False,
            "situacao": resultado["situacao"], "whatsapp_ok": resultado["whatsapp_ok"],
            "email_ok": resultado["email_ok"], "canais": resultado["canais"] or False,
        })
        if resultado["situacao"] == NENHUM:
            Canal._gz_email_cancelar(mail_id)       # este código não vale: não sai pela fila
            registro._gz_codigo_sem_envio(resultado, origem, email)
        registro.write({
            "email_codigo": email or False, "codigo_enviado_em": fields.Datetime.now(),
            "codigo_destinos": "%s|%s" % (so_digitos(celular)[-11:], email or ""),
            "codigo_situacao": resultado["situacao"],
            "codigo_whatsapp_ok": resultado["whatsapp_ok"],
            "codigo_email_ok": resultado["email_ok"], "codigo_canais": resultado["canais"],
            "codigo_aviso": resultado["aviso"], "codigo_aviso_equipe": resultado["aviso_equipe"],
        })
        if resultado["situacao"] == SO_EMAIL:
            _logger.info("GZ autoatendimento: código do pedido %s só pelo e-mail (%s).",
                         registro.id, resultado["whatsapp_motivo"])
        return resultado

    def _gz_conferir_destino_do_codigo(self, celular):
        """Obra 0811 (N2b): o código não sai (UserError com a frase neutra, a mesma de quando o
        canal do cadastro não levou — FW2-M1: a página não diz o porquê) quando a pessoa do pedido
        não recebe mais mensagens (`res.partner._gz_recebe_mensagens`: falecimento informado ou
        confirmado) ou quando `celular` foi marcado como errado pela recepção para esta pessoa."""
        self.ensure_one()
        registro = self.sudo()
        pessoas = registro.titular_id | registro.cadastro_existente_id \
            | registro.titular_vinculo_id.paciente_id
        suspensa = any(not pessoa._gz_recebe_mensagens() for pessoa in pessoas)
        errado = bool(celular) and chave_celular(celular) in registro._gz_chaves_erradas()
        if suspensa or errado:
            _logger.info("GZ autoatendimento: o código do pedido %s não sai (%s).", registro.id,
                         "mensagens suspensas" if suspensa else "número marcado como errado")
            raise UserError(self.env._("Não conseguimos enviar o código agora. Procure a recepção "
                                       "da sua unidade ou tente mais tarde."))
        return True

    def _gz_codigo_sem_envio(self, resultado, origem, email):
        """Os dois canais falharam: a frase honesta, com o caminho (UserError)."""
        self.ensure_one()
        numero = self.sudo()._gz_empresa()._gz_adesao_recepcao()["numero"]
        motivo = resultado["whatsapp_motivo"]
        if motivo == WA_TESTE:
            raise UserError(self.env._(
                "Sistema em modo de teste: o código não saiu porque falta o número de teste do "
                "WhatsApp."))
        if motivo == WA_SEM_WHATSAPP:
            # o número não tem WhatsApp e o e-mail não levou o código: o caminho é outro número
            if origem == "cadastro":
                texto = self.env._(
                    "O número do seu cadastro não tem WhatsApp. Toque em \"Não tenho mais esse "
                    "número\" e informe o seu celular")
            elif origem == "digitado":
                texto = self.env._(
                    "Este número não tem WhatsApp. Confira o número ou informe outro celular, com "
                    "WhatsApp")
            else:
                texto = self.env._("O celular do seu pedido não tem WhatsApp")
            if numero:
                raise UserError(self.env._("%(t)s. Ou ligue para a recepção: %(n)s.",
                                           t=texto, n=numero))
            raise UserError(self.env._("%s. Ou ligue para a recepção.", texto))
        registro = self.sudo()
        if registro.titular_vinculo_id or registro.cadastro_existente_id or (
                registro.titular_id and not registro.titular_criado):
            # CPF que JÁ tinha cadastro (FW2-M1): o código só vai aos canais do cadastro — a frase não diz
            # quais existem nem por que não saiu.
            raise UserError(self.env._("Não conseguimos enviar o código agora. Procure a recepção "
                                       "da sua unidade ou tente mais tarde."))
        if numero:
            raise UserError(self.env._("%(a)s Se continuar, fale com a recepção: %(n)s.",
                                       a=resultado["aviso"], n=numero))
        raise UserError(resultado["aviso"])

    # ── a confirmação ────────────────────────────────────────────────
    def _gz_codigo_confirmado(self, celular_novo=False):
        """O código acabou de ser confirmado: o celular conta como confirmado só se o WhatsApp
        aceitou o envio desse código (para o celular atual do pedido). `celular_novo`: o celular
        do pedido acabou de mudar (o anterior não conta mais)."""
        for registro in self.sudo():
            ok = registro.codigo_whatsapp_ok
            confirmado = ok if celular_novo else (registro.celular_confirmado_wa or ok)
            registro.write({"celular_confirmado_wa": confirmado,
                            "celular_nao_confirmado": not confirmado})
            if not confirmado:
                registro._gz_alertar(self.env._(
                    "Celular não confirmado: o código chegou só por e-mail (o WhatsApp não "
                    "aceitou o envio)."))
        return True

    def _gz_metodo_autenticacao(self):
        """O método da evidência do código confirmado agora (o contrato com o `gz_sign`)."""
        self.ensure_one()
        registro = self.sudo()
        if not registro.codigo_situacao:
            return "codigo_whatsapp"             # pedido de antes da FW2 (só WhatsApp)
        if registro.codigo_whatsapp_ok and registro.codigo_email_ok:
            return "codigo_whatsapp_email"
        if registro.codigo_email_ok:
            return "codigo_email"
        return "codigo_whatsapp"

    @api.model
    def _cron_expirar(self, limite=500):
        """A rotina diária também apaga o registro dos envios de código com mais de 30 dias."""
        resultado = super()._cron_expirar(limite=limite)
        try:
            with self.env.cr.savepoint():
                self.env["gz.clinica.adesao.codigo"]._gz_limpar()
        except Exception:  # noqa: BLE001 — limpeza; a rotina segue
            _logger.exception("GZ autoatendimento: limpeza do registro de códigos falhou")
        return resultado

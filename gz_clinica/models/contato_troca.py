# -*- coding: utf-8 -*-
"""Troca de contato provada do associado (obra 0811, lote N1a — PLANO §3.1/§3.2; ENG-CONTATO §2).

**O que resolve.** O celular e o e-mail do cadastro são o CANAL do associado: para lá vão códigos,
links, cópias e o "Esqueci a senha". Até a obra 0811 eles mudavam por qualquer porta (backend, CRM,
MCP, portal, aditivo, aprovação), sem prova, sem registro e sem aviso ao contato antigo. Agora:

* **uma porta só** — `res.partner._gz_atualizar_contato`: o código vai ao contato NOVO (link + código;
  a pessoa digita no PRÓPRIO aparelho, na página pública `/contato/confirmar/<token>`, CD-1), o
  registro imutável `gz.clinica.contato.troca` guarda quem, onde, como e quando; o contato antigo
  recebe um aviso sem dado pessoal; credenciais abertas caem (`_gz_contato_trocado`, os donos de
  cada credencial estendem);
* **a trava** — `res.partner.write` recusa phone/email de contato protegido (titular) fora da marca
  do servidor `gz_contato_troca` (`gz_marcas.py`), também em `sudo` e para o administrador: todas
  as portas de fora gravam em `sudo` (SEG-1);
* **a espera de segurança de 7 dias** (`carencia_ate`; a palavra "carência" nunca aparece em texto,
  PRD-3) só para o que é pedido À DISTÂNCIA e onde há dinheiro ou acesso (`ACOES_CARENCIA`:
  o cancelamento; o "Esqueci a senha", o código do aplicativo) — a equipe no balcão libera o portal,
  o aplicativo e a senha (conselho V3, BUG-03; a exclusão, a troca de UC e a nova troca saíram);
* **90 dias**: a 2ª troca confirmada dentro deles fica com o gestor;
* **o gestor tira o celular** (o número não é mais da pessoa) ou o troca por um FIXO, sem código e
  com motivo (`_gz_tirar_celular`, conselho V3, BUG-02): registro `como="gestor"`, sem espera;
* **"Juntar contatos"**: contato com contrato só pelo administrador e com o mesmo contato
  (`_gz_contato_conferir_juncao`, conselho V3, ENG-03).

Decisão do dono de 08/11 22:22 (O7): antes da assinatura o contato é dado do PEDIDO (a adesão e a
área corrigem direto e refazem o termo); depois, só esta troca, presencial, com o código no aparelho
da pessoa. Por isso o núcleo não tem troca "por telefone" nem a exceção do "cadastro que nasceu
errado": `como` é "presente" ou "aprovacao" (com a prova do pedido).

Quem chama roda em `sudo` e conferiu antes o acesso (a área pela porta; o backend pelo papel). Os
métodos com `_` não são chamáveis por RPC.
"""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, time, timedelta

import pytz
from markupsafe import Markup
from psycopg2 import errors as pg_errors

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

from . import codigo_dois_canais as canais
from .contato import (celular_formatado, celular_valido, chave_celular, cpf_valido,
                      email_normalizado, email_valido, fixo_formatado, fixo_valido,
                      primeiro_nome, so_digitos)
from .gz_marcas import MARCA, gz_marca, gz_na_carga_do_modulo

_logger = logging.getLogger(__name__)

# ── Constantes (fixas no código: orçamento de configuração zero, PRD §0) ─────────────────────────
CARENCIA_DIAS = 7
JANELA_TROCAS_DIAS = 90
RETENCAO_ANTIGO_ANOS = 5
CODIGO_MINUTOS = 10
TENTATIVAS_MAX = 5
ENVIOS_MAX = 3
REENVIO_INTERVALO_S = 60
AGUARDANDO_HORAS = 24
# Conselho V3, ENG-02: o teto de 24 h por PESSOA saiu (travava o caso legítimo no balcão) — a troca
# fica com a validade de 10 min e as 5 tentativas do código. `ENVIOS_MAX` e `REENVIO_INTERVALO_S`
# ficam: são por troca (cancelar e começar de novo não tem limite) e a área os importa.
# A6 (levantamento de 11/11/2026, dono: "A6 entra"): volta SÓ o teto por DESTINO — 10 códigos ao
# mesmo celular/e-mail em 24 h, somando todas as trocas — contra o número da empresa disparando
# códigos em massa a um estranho e o bloqueio do WhatsApp. Folgado de propósito (dono, 11/11 11:42:
# "não exagere na dose"): a recepção que reenvia e recomeça com a mesma pessoa não chega nele.
CODIGOS_POR_DESTINO_DIA = 10
TEXTO_TETO_DESTINO = "Este contato já recebeu muitos códigos hoje. Tente de novo amanhã."

#: a marca do servidor que libera gravar phone/email de contato protegido e o registro da troca
MARCA_TROCA = "gz_contato_troca"
#: a marca do expurgo (o padrão de `api_sessao.py`): só limpa o contato antigo inteiro
MARCA_EXPURGO = "gz_expurgo_retencao"
#: só o login que acompanha a troca (sem o "Security Update: Login Changed" do Odoo) — chave
#: própria, posta só nessa gravação: os outros avisos de segurança seguem valendo sob a marca da troca
MARCA_LOGIN_TROCA = "gz_login_da_troca"
CAMPOS_CONTATO = frozenset({"phone", "email"})
CAMPOS_ANTIGO = frozenset({"antigo_telefone", "antigo_email"})
#: o contato inteiro guardado no registro (o anterior, o novo e a evidência do envio): só o
#: administrador lê, e o expurgo de 5 anos limpa (Q13; CD-2 — o "novo" de hoje é o "antigo" da troca
#: seguinte)
CAMPOS_EXPURGO = CAMPOS_ANTIGO | frozenset({"novo_telefone", "novo_email", "codigo_canais"})
#: o que se grava uma vez só DEPOIS de confirmada (o fim do `_gz_aplicar`; nunca fica vazio)
CAMPOS_DO_FIM = frozenset({"revogados", "aviso_antigo"})

COMOS = [("presente", "Pessoa presente"), ("aprovacao", "Aprovação do pedido"),
         ("gestor", "Celular tirado pelo gestor (sem código)")]
ESTADOS = [("aguardando", "Esperando a confirmação"), ("confirmada", "Confirmada"),
           ("expirada", "Venceu"), ("cancelada", "Cancelada")]
CANAIS = ("celular", "email")

#: as ações pedidas À DISTÂNCIA que esperam 7 dias depois de uma troca (Q10). Conselho V3 (BUG-03 e
#: "espera em 5 ações"): fica onde há dinheiro (o cancelamento) e o acesso pedido de fora (o "Esqueci
#: a senha", o código do aplicativo); a exclusão, a troca de UC e a nova troca saíram (eram becos).
ACOES_CARENCIA = {
    "cancelar": "o cancelamento",
    "acesso": "o acesso ao portal",
}

TEXTO_TRAVA = ("O celular e o e-mail de quem é titular só mudam pelo \"Atualizar contato\" (código no "
               "contato novo, registro e aviso ao contato antigo): no Odoo, o botão \"Atualizar "
               "contato\" no contato (gestor) — ou na ficha da Gestão de Contratos.")
TEXTO_DOCUMENTO = "Marque que conferiu o documento original com foto."
TEXTO_PREENCHA = "Preencha o celular novo ou o e-mail novo."
TEXTO_CELULAR = "Confira o número: celular tem DDD e 9 dígitos, como (48) 99999-9999."
TEXTO_FIXO = "Este número parece fixo. O código só chega em celular com WhatsApp."
TEXTO_EMAIL = "Confira o e-mail: falta o @ ou o final (ex.: nome@gmail.com)."
TEXTO_MESMO_CELULAR = "Este já é o celular do cadastro. Nada a trocar."
TEXTO_MESMO_EMAIL = "Este já é o e-mail do cadastro. Nada a trocar."
TEXTO_CELULAR_EQUIPE = "Este celular é de alguém da equipe. Use o celular da própria pessoa."
TEXTO_EMAIL_EQUIPE = "Este e-mail é de um usuário do sistema. Use o e-mail da própria pessoa."
TEXTO_SEM_WHATSAPP = ("A mensagem não saiu: o WhatsApp não aceitou este número. Ele tem WhatsApp? "
                      "Se não tiver, use o e-mail.")
TEXTO_WHATSAPP_FORA = ("A mensagem não saiu: o WhatsApp está fora do ar agora. Tente de novo em "
                       "alguns minutos ou use o e-mail.")
TEXTO_EMAIL_FALHOU = "A mensagem não saiu: o e-mail não foi aceito. Confira o endereço."
TEXTO_FALECIDO = ("Há um falecimento registrado para esta pessoa. A troca de contato fica com o "
                  "gestor.")
TEXTO_LINK_NEUTRO = "Este link não vale mais. Peça um novo na recepção."
#: os motivos do fim (a área mostra B11/B12 por eles)
MOTIVO_NAO_PEDI = "A pessoa tocou em \"Não pedi esta troca\" no celular. Nada foi trocado."
MOTIVO_VENCEU = "O código venceu sem confirmação. Nada foi trocado."
MOTIVO_TENTATIVAS = "Código errado muitas vezes. Nada foi trocado."
MOTIVO_SUBSTITUIDA = "Outra troca de contato foi iniciada para esta pessoa."
MOTIVO_OUTRA_CONFIRMADA = "Outra troca de contato foi confirmada antes desta."


def _hmac(env, mensagem):
    segredo = env["ir.config_parameter"].sudo().get_param("database.secret", "")
    return hmac.new(segredo.encode(), mensagem.encode(), hashlib.sha256).hexdigest()


def hash_link(env, token):
    """O que o banco guarda do token do link (nunca o token)."""
    return _hmac(env, "contato-link:%s" % (token or ""))


def fim_do_dia_local(momento, fuso):
    """O primeiro instante (UTC, sem fuso) do dia LOCAL seguinte ao de `momento` — a espera de 7
    dias acaba no fim do 7º dia na unidade ("no dia 8, volta ao normal", pela data local)."""
    seguinte = pytz.UTC.localize(momento).astimezone(fuso).date() + timedelta(days=1)
    return fuso.localize(datetime.combine(seguinte, time.min)).astimezone(pytz.UTC).replace(
        tzinfo=None)


def espera_dias(carencia_ate, fuso):
    """A espera em DIAS no fuso da unidade: `{"ultimo_dia": date, "dia_livre": date}`.
    `carencia_ate` é o primeiro INSTANTE livre (00:00 local do 8º dia): o último dia de espera é o
    dia anterior a ele, e o dia livre é o dele."""
    livre = pytz.UTC.localize(carencia_ate).astimezone(fuso)
    return {"ultimo_dia": (livre - timedelta(seconds=1)).date(), "dia_livre": livre.date()}


def _autor_gestor(autor):
    """O autor tem o papel de gestor da clínica (ou é o administrador do sistema)?"""
    usuario = autor.sudo()
    return bool(usuario) and (usuario.has_group("gz_clinica.group_gestor")
                              or usuario.has_group("base.group_system"))


class GzClinicaContatoTroca(models.Model):
    """O registro de uma troca de contato. Ninguém altera nem apaga (Q13, SEG-14)."""

    _name = "gz.clinica.contato.troca"
    _description = "Atualização de contato do associado"
    _order = "id desc"

    name = fields.Char("Número", readonly=True, index=True, copy=False)
    partner_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                 index=True, ondelete="restrict")
    company_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True, ondelete="restrict",
                                 help="A unidade onde a troca aconteceu.")
    estado = fields.Selection(ESTADOS, "Situação", required=True, readonly=True, index=True,
                              default="aguardando")
    como = fields.Selection(COMOS, "Como", required=True, readonly=True)
    iniciada_em = fields.Datetime("Iniciada em", readonly=True, index=True,
                                  default=fields.Datetime.now)
    autor_id = fields.Many2one("res.users", "Quem fez", required=True, readonly=True,
                               ondelete="restrict")
    documento_conferido = fields.Boolean("Documento com foto conferido", readonly=True)
    origem = fields.Char("Origem", readonly=True,
                         help="Gestão de Contratos, Odoo ou a aprovação do pedido.")
    origem_ref = fields.Char("Referência da origem", readonly=True)
    trocou_celular = fields.Boolean("Troca o celular", readonly=True)
    trocou_email = fields.Boolean("Troca o e-mail", readonly=True)
    # Q13 / CD-2: o contato ANTIGO inteiro, só o administrador lê, por 5 anos
    antigo_telefone = fields.Char("Celular anterior", readonly=True, groups="base.group_system")
    antigo_email = fields.Char("E-mail anterior", readonly=True, groups="base.group_system")
    tem_antigo = fields.Boolean("Contato anterior guardado", compute="_compute_tem_antigo",
                                compute_sudo=True,
                                help="O contato anterior está guardado (só o administrador vê).")
    # CD-2: o contato NOVO de hoje é o ANTIGO da troca seguinte — também só o administrador lê (o
    # gestor vê quem, quando, onde e como confirmou; a área e o assistente leem pelo servidor)
    novo_telefone = fields.Char("Celular novo", readonly=True, groups="base.group_system")
    novo_email = fields.Char("E-mail novo", readonly=True, groups="base.group_system")
    # códigos e links: só o HMAC, e só o administrador lê
    codigo_celular_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    codigo_email_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    link_celular_hash = fields.Char(readonly=True, copy=False, index=True,
                                    groups="base.group_system")
    link_email_hash = fields.Char(readonly=True, copy=False, index=True,
                                  groups="base.group_system")
    codigo_validade = fields.Datetime("Código vale até", readonly=True)
    tentativas_celular = fields.Integer("Tentativas no celular", readonly=True)
    tentativas_email = fields.Integer("Tentativas no e-mail", readonly=True)
    codigo_tentativas = fields.Integer("Tentativas", compute="_compute_codigo_tentativas")
    codigo_envios = fields.Integer("Envios do código", readonly=True)
    codigo_enviado_em = fields.Datetime("Último envio do código", readonly=True)
    codigo_canais = fields.Char("Envio do código", readonly=True, groups="base.group_system",
                                help="Para onde o código foi e se o provedor aceitou (o contato NOVO).")
    confirmado_celular_em = fields.Datetime("Celular confirmado em", readonly=True)
    confirmado_email_em = fields.Datetime("E-mail confirmado em", readonly=True)
    prova = fields.Text("Prova", readonly=True)
    confirmada_em = fields.Datetime("Confirmada em", readonly=True, index=True)
    carencia_ate = fields.Datetime(
        "Espera de segurança até", readonly=True, index=True,
        help="Até este instante (o fim do 7º dia depois da troca, na hora da unidade), o "
             "cancelamento e o acesso ao portal ou ao aplicativo pedidos à distância ficam só no "
             "balcão, com a pessoa presente.")
    liberada_por_gestor = fields.Boolean("Liberada pelo gestor", readonly=True,
                                         help="2ª troca em 90 dias, feita por quem é gestor.")
    compartilhado = fields.Char("Aviso de celular compartilhado", readonly=True)
    aviso_antigo = fields.Char("Aviso ao contato anterior", readonly=True)
    revogados = fields.Text("O que deixou de valer", readonly=True)
    motivo_fim = fields.Char("Por que terminou", readonly=True)

    def _compute_tem_antigo(self):
        for troca in self:
            troca.tem_antigo = bool(troca.antigo_telefone or troca.antigo_email)

    @api.depends("tentativas_celular", "tentativas_email")
    def _compute_codigo_tentativas(self):
        for troca in self:
            troca.codigo_tentativas = troca.tentativas_celular + troca.tentativas_email

    # ── Imutável ──────────────────────────────────────────────────────────────────────────────
    def _gz_pelo_servidor(self):
        return bool(self.env.su and gz_marca(self.env, MARCA_TROCA))

    @api.model_create_multi
    def create(self, vals_list):
        if not self._gz_pelo_servidor():
            raise UserError(self.env._(
                "O registro da troca de contato nasce só pelo \"Atualizar contato\"."))
        for vals in vals_list:
            vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                "gz.clinica.contato.troca") or "ATC"
        return super().create(vals_list)

    def write(self, vals):
        if self._gz_e_expurgo(vals):
            return super().write(vals)
        if not self._gz_pelo_servidor():
            raise UserError(self.env._("O registro da troca de contato não se altera."))
        finais = self.filtered(lambda t: t.estado != "aguardando")
        if finais:
            # o fim do `_gz_aplicar` grava UMA vez o que caiu e o aviso ao contato antigo
            uma_vez = set(vals) <= CAMPOS_DO_FIM and all(
                not troca[campo] for troca in finais for campo in vals)
            if not uma_vez:
                raise UserError(self.env._("O registro da troca de contato não se altera."))
        return super().write(vals)

    def _gz_e_expurgo(self, vals):
        """O expurgo de 5 anos (Q13): só limpa o contato inteiro guardado (o anterior, o novo e a
        evidência do envio), só pela rotina, só o vencido."""
        if not (self.env.su and gz_marca(self.env, MARCA_EXPURGO)):
            return False
        if not set(vals) <= CAMPOS_EXPURGO or any(vals.values()):
            raise UserError(self.env._("O expurgo só limpa o contato guardado."))
        limite = fields.Datetime.now() - timedelta(days=365 * RETENCAO_ANTIGO_ANOS)
        if any((troca.confirmada_em or troca.iniciada_em) > limite for troca in self):
            raise UserError(self.env._("Registro ainda no prazo de guarda (5 anos)."))
        return True

    @api.ondelete(at_uninstall=False)
    def _gz_nunca_apagar(self):
        raise UserError(self.env._("O registro da troca de contato não se apaga."))

    # ── Código e link ─────────────────────────────────────────────────────────────────────────
    def _gz_hash_codigo(self, canal, codigo):
        """HMAC com o segredo do banco sobre "<id>:<canal>:<código>" (SEG-13)."""
        self.ensure_one()
        return _hmac(self.env, "troca:%s:%s:%s" % (self.id, canal, codigo))

    def _gz_canais_que_mudam(self):
        self.ensure_one()
        return [canal for canal in CANAIS
                if (self.trocou_celular if canal == "celular" else self.trocou_email)]

    def _gz_canais_faltando(self):
        self.ensure_one()
        return [canal for canal in self._gz_canais_que_mudam()
                if not self["confirmado_%s_em" % canal]]

    def _gz_whatsapp(self, telefone, texto):
        """O WhatsApp DIRETO (transacional, também no modo restrito: é ato da equipe). Ponto único
        para os testes trocarem o envio. Devolve `{"ok", "motivo"}`; nenhuma exceção sobe."""
        return canais.whatsapp_direto(self.env, telefone, texto, "gz_clinica_contato")

    def _gz_email(self, email, assunto, texto):
        """O e-mail da troca (código ao novo, aviso ao antigo). Devolve `{"ok", "fila", "erro"}`."""
        resultado, _mail_id = canais.enviar_aviso(self.env, email, assunto, texto,
                                                  self.company_id)
        return resultado

    def _gz_texto_codigo(self, canal, codigo, link):
        """A1 / A1e (caderno de textos do PRD §5-A)."""
        alvo = "este celular" if canal == "celular" else "este e-mail"
        return self.env._(
            "*%(codigo)s* é o seu código Convsul para confirmar %(alvo)s no seu cadastro.\n"
            "Abra o link e digite o código lá: %(link)s\n"
            "Vale por %(minutos)s minutos. Não passe este código para ninguém, nem para a "
            "recepção.\n"
            "Não está na Convsul agora? Ignore esta mensagem: nada será trocado.",
            codigo=codigo, alvo=alvo, link=link, minutos=CODIGO_MINUTOS)

    def _gz_conferir_teto_destino(self):
        """A6: 10 códigos ao mesmo destino em 24 h, somando as trocas de todo mundo (o mesmo
        celular digitado para várias pessoas conta junto). Devolve o texto da recusa, ou ""."""
        self.ensure_one()
        faltando = self._gz_canais_faltando()
        alvos = {campo: valor for canal, campo, valor in (
            ("celular", "novo_telefone", self.novo_telefone),
            ("email", "novo_email", self.novo_email)) if canal in faltando and valor}
        if not alvos:
            return ""
        desde = fields.Datetime.now() - timedelta(hours=24)
        dominio = Domain.OR([[(campo, "=", valor)] for campo, valor in alvos.items()])
        recentes = self.sudo().search(Domain("iniciada_em", ">=", desde) & dominio)
        for campo, valor in alvos.items():
            enviados = sum(recentes.filtered(lambda t, c=campo, v=valor: t[c] == v)
                           .mapped("codigo_envios"))
            if enviados >= CODIGOS_POR_DESTINO_DIA:
                return self.env._(TEXTO_TETO_DESTINO)
        return ""

    def _gz_enviar_codigos(self):
        """Gera código e link NOVOS para cada canal que muda e ainda não confirmou, e manda: o
        celular novo pelo WhatsApp, o e-mail novo pelo e-mail. Devolve `{"ok", "erro", "canais"}`.
        Grava antes de mandar (o hash do código e do link; a contagem de envios)."""
        self.ensure_one()
        agora = fields.Datetime.now()
        base = self.get_base_url()
        envios, mensagens = {}, {}
        vals = {"codigo_validade": agora + timedelta(minutes=CODIGO_MINUTOS),
                "codigo_enviado_em": agora, "codigo_envios": self.codigo_envios + 1}
        for canal in self._gz_canais_faltando():
            codigo = "%06d" % secrets.randbelow(10 ** 6)
            token = secrets.token_urlsafe(32)
            vals["codigo_%s_hash" % canal] = self._gz_hash_codigo(canal, codigo)
            vals["link_%s_hash" % canal] = hash_link(self.env, token)
            vals["tentativas_%s" % canal] = 0
            link = "%s/contato/confirmar/%s" % (base, token)
            mensagens[canal] = (codigo, self._gz_texto_codigo(canal, codigo, link))
        self.write(vals)
        if "celular" in mensagens:
            envios["celular"] = self._gz_whatsapp(self.novo_telefone, mensagens["celular"][1])
        if "email" in mensagens:
            codigo, texto = mensagens["email"]
            envios["email"] = self._gz_email(
                self.novo_email, self.env._("Seu código Convsul: %s", codigo), texto)
        resultado = canais.resultado(
            self.env, self.novo_email if "email" in envios else "", envios.get("email") or {},
            self.novo_telefone if "celular" in envios else "", envios.get("celular") or {})
        self.write({"codigo_canais": resultado["canais"] or False})
        erro = ""
        if "celular" in envios and not envios["celular"].get("ok"):
            erro = TEXTO_SEM_WHATSAPP if envios["celular"].get("motivo") == "sem_whatsapp" \
                else TEXTO_WHATSAPP_FORA
        elif "email" in envios and not (envios["email"].get("ok") or envios["email"].get("fila")):
            erro = TEXTO_EMAIL_FALHOU
        return {"ok": not erro, "erro": self.env._(erro) if erro else "", "canais": envios}

    # ── Fim ───────────────────────────────────────────────────────────────────────────────────
    def _gz_finalizar(self, estado, motivo):
        """Encerra as trocas que ainda esperam (nada foi trocado): `expirada` ou `cancelada`."""
        abertas = self.filtered(lambda t: t.estado == "aguardando")
        if abertas:
            abertas.sudo().with_context(**{MARCA_TROCA: MARCA}).write({
                "estado": estado, "motivo_fim": motivo, "codigo_celular_hash": False,
                "codigo_email_hash": False, "link_celular_hash": False,
                "link_email_hash": False})
        return True

    def _gz_cancelar(self, motivo):
        """Cancela a troca que espera a confirmação (a recepção desistiu, o número estava errado).
        Nada é trocado. Devolve True."""
        return self._gz_finalizar("cancelada", motivo or self.env._("Cancelada pela recepção."))

    # ── Reenviar ──────────────────────────────────────────────────────────────────────────────
    def _gz_reenviar_codigo(self):
        """Código E link NOVOS aos canais que ainda faltam (≤ 3 envios por troca, 1 minuto entre
        eles; as tentativas recomeçam). Devolve `{"ok", "erro", "envios", "restam_envios",
        "expira_em", "pode_em"}`; nunca levanta por regra (a tela mostra o erro)."""
        self.ensure_one()
        troca = self.sudo().with_context(**{MARCA_TROCA: MARCA})
        self.env.cr.execute("SELECT id FROM gz_clinica_contato_troca WHERE id = %s "
                            "FOR NO KEY UPDATE", (troca.id,))
        troca.invalidate_recordset()
        agora = fields.Datetime.now()
        resposta = {"ok": False, "erro": "", "envios": troca.codigo_envios,
                    "restam_envios": max(ENVIOS_MAX - troca.codigo_envios, 0),
                    "expira_em": troca.codigo_validade, "pode_em": False}
        if troca.estado != "aguardando":
            resposta["erro"] = self.env._("Esta troca não está mais esperando a confirmação.")
            return resposta
        if troca.codigo_envios >= ENVIOS_MAX:
            resposta["erro"] = self.env._(
                "O código já foi enviado %s vezes. Cancele e comece de novo.", ENVIOS_MAX)
            return resposta
        pode_em = (troca.codigo_enviado_em or agora) + timedelta(seconds=REENVIO_INTERVALO_S)
        if troca.codigo_enviado_em and agora < pode_em:
            resposta.update(erro=self.env._("Espere 1 minuto para reenviar."), pode_em=pode_em)
            return resposta
        teto = troca._gz_conferir_teto_destino()
        if teto:
            resposta["erro"] = teto
            return resposta
        envio = troca._gz_enviar_codigos()
        resposta.update(ok=envio["ok"], erro=envio["erro"], envios=troca.codigo_envios,
                        restam_envios=max(ENVIOS_MAX - troca.codigo_envios, 0),
                        expira_em=troca.codigo_validade,
                        pode_em=agora + timedelta(seconds=REENVIO_INTERVALO_S))
        return resposta

    # ── A página pública (CD-1) ───────────────────────────────────────────────────────────────
    @api.model
    def _gz_por_token(self, token):
        """(troca, canal) do link, ou (vazio, ""). Só a troca que espera."""
        Troca = self.sudo()
        if not token or len(token) > 128:
            return Troca.browse(), ""
        alvo = hash_link(self.env, token)
        troca = Troca.search([("estado", "=", "aguardando"), "|",
                              ("link_celular_hash", "=", alvo), ("link_email_hash", "=", alvo)],
                             limit=1)
        if not troca:
            return Troca.browse(), ""
        return troca, ("celular" if troca.link_celular_hash == alvo else "email")

    @api.model
    def _gz_link_situacao(self, token):
        """O que a página mostra no GET — só leitura (a prévia do WhatsApp abre GET): `{"valido",
        "canal", "unidade", "confirmado"}`. Nada de nome, CPF ou contato."""
        troca, canal = self._gz_por_token(token)
        agora = fields.Datetime.now()
        if not troca or not troca.codigo_validade or troca.codigo_validade < agora:
            return {"valido": False, "canal": "", "unidade": "", "confirmado": False}
        return {"valido": True, "canal": canal,
                "unidade": troca.company_id._gz_contato_nome_unidade(),
                "confirmado": bool(troca["confirmado_%s_em" % canal])}

    @api.model
    def _gz_confirmar_por_link(self, token, codigo):
        """O código digitado na página do link. `{"ok", "erro", "restam", "pronto"}` (+ "canal",
        "unidade"). `erro` ∈ "" · "link" (inválido ou vencido: a página responde neutro) ·
        "codigo" (errado; `restam` tentativas) · "tentativas" (5 erros: a troca é cancelada).
        Nunca levanta por código errado: a tentativa é CONTADA ANTES de comparar e gravada na
        transação de quem chama (SEG-12). Quando todos os canais que mudam confirmaram, aplica."""
        troca, canal = self._gz_por_token(token)
        neutro = {"ok": False, "erro": "link", "restam": 0, "pronto": False, "canal": canal,
                  "unidade": ""}
        if not troca:
            return neutro
        troca = troca.with_context(**{MARCA_TROCA: MARCA})
        self.env.cr.execute("SELECT id FROM gz_clinica_contato_troca WHERE id = %s "
                            "FOR NO KEY UPDATE", (troca.id,))
        troca.invalidate_recordset()
        if troca.estado != "aguardando" or troca["link_%s_hash" % canal] != hash_link(
                self.env, token) or not troca.codigo_validade \
                or troca.codigo_validade < fields.Datetime.now():
            return neutro
        neutro["unidade"] = troca.company_id._gz_contato_nome_unidade()
        if troca["confirmado_%s_em" % canal]:
            return dict(neutro, ok=True, erro="", restam=TENTATIVAS_MAX,
                        pronto=not troca._gz_canais_faltando())
        feitas = troca["tentativas_%s" % canal] + 1
        troca.write({"tentativas_%s" % canal: feitas})
        certo = hmac.compare_digest(troca["codigo_%s_hash" % canal] or "",
                                    troca._gz_hash_codigo(canal, so_digitos(codigo)[:6]))
        if not certo:
            restam = max(TENTATIVAS_MAX - feitas, 0)
            if not restam:
                troca._gz_finalizar("cancelada", MOTIVO_TENTATIVAS)
                return dict(neutro, erro="tentativas")
            return dict(neutro, erro="codigo", restam=restam)
        troca.write({"confirmado_%s_em" % canal: fields.Datetime.now(),
                     "codigo_%s_hash" % canal: False})
        pronto = not troca._gz_canais_faltando()
        if pronto and not troca._gz_aplicar():
            # outra troca desta pessoa foi confirmada antes: esta foi cancelada, nada foi aplicado
            return neutro
        return dict(neutro, ok=True, erro="", restam=TENTATIVAS_MAX - feitas, pronto=pronto)

    @api.model
    def _gz_recusar_por_link(self, token):
        """"Não pedi esta troca" (POST): a troca é cancelada, nada muda. Devolve True se havia
        troca para cancelar (a página responde igual nos dois casos)."""
        troca, _canal = self._gz_por_token(token)
        if not troca:
            return False
        troca._gz_finalizar("cancelada", MOTIVO_NAO_PEDI)
        return True

    # ── Aplicar (ENG §2.3) ────────────────────────────────────────────────────────────────────
    def _gz_aplicar(self, prova=""):
        """Grava o contato novo no cadastro e fecha a troca: confere se outra troca passou na
        frente, grava com a marca e sem histórico nativo (`mail_notrack`), confirma (com a espera
        de 7 dias), derruba o que estava aberto (`_gz_contato_trocado`), avisa o contato antigo e
        anota no cadastro — nunca o contato antigo (Q13). Devolve True; False se outra troca passou
        na frente."""
        self.ensure_one()
        troca = self.sudo().with_context(**{MARCA_TROCA: MARCA})
        parceiro = troca.partner_id
        self.env.cr.execute("SELECT id FROM res_partner WHERE id = %s FOR NO KEY UPDATE",
                            (parceiro.id,))
        parceiro.invalidate_recordset(["phone", "email"])
        agora = fields.Datetime.now()
        if troca.estado != "aguardando":
            return False
        # 1. outra troca confirmada depois que esta nasceu (o envio e a confirmação são dois
        # momentos): esta não vale mais
        if troca.search_count([("partner_id", "=", parceiro.id), ("estado", "=", "confirmada"),
                               ("id", "!=", troca.id),
                               ("confirmada_em", ">=", troca.iniciada_em)]):
            troca._gz_finalizar("cancelada", MOTIVO_OUTRA_CONFIRMADA)
            return False
        # 2. o cadastro
        antigo_telefone, antigo_email = parceiro.phone or False, parceiro.email or False
        valores = {}
        if troca.trocou_celular:
            valores["phone"] = troca.novo_telefone
        if troca.trocou_email:
            valores["email"] = troca.novo_email
        parceiro.with_context(**{MARCA_TROCA: MARCA, "mail_notrack": True}).write(valores)
        # `mail_notrack` não basta: se o contato já foi gravado nesta transação (a aprovação grava
        # o nome antes), o `mail` guardou o celular e o e-mail de ANTES e, no commit, registraria
        # a diferença no histórico — o contato anterior à vista de todo interno
        parceiro._gz_contato_sem_rastro(valores)
        # 3. a troca, confirmada (o contato antigo vai junto: o gancho o lê na troca). O celular
        # tirado pelo gestor (BUG-02) não abre a espera: nenhum código vai a canal novo
        prova_texto = prova or troca._gz_prova_do_codigo()
        troca.write({
            "estado": "confirmada", "confirmada_em": agora,
            "carencia_ate": False if troca.como == "gestor" else fim_do_dia_local(
                agora + timedelta(days=CARENCIA_DIAS), troca.company_id._gz_fuso()),
            "antigo_telefone": antigo_telefone if troca.trocou_celular else False,
            "antigo_email": antigo_email if troca.trocou_email else False,
            "prova": prova_texto, "codigo_celular_hash": False, "codigo_email_hash": False,
            "link_celular_hash": False, "link_email_hash": False,
        })
        # 4. o que caiu (cada dono estende o gancho)
        revogados = parceiro._gz_contato_trocado(troca) or []
        # 5. o aviso ao contato antigo — não ao número que o gestor tirou: ele não é mais da
        # pessoa (BUG-02)
        aviso = self.env._("Sem aviso: o gestor tirou o celular (o número não é mais da pessoa).") \
            if troca.como == "gestor" else troca._gz_avisar_antigo(antigo_telefone, antigo_email)
        troca.write({"revogados": "\n".join(revogados) or self.env._("Nada a revogar."),
                     "aviso_antigo": aviso or self.env._("Sem aviso.")})
        # 6. a nota no cadastro: sem número nem e-mail (o contato atual está na ficha; o desta
        # troca seria o ANTIGO da próxima — CD-2/Q13)
        troca._gz_anotar()
        return True

    def _gz_espera_dias(self):
        """A espera de 7 dias desta troca em dias, no fuso da unidade: `{"ultimo_dia",
        "dia_livre"}` (date) — ou False se a troca não abriu espera. Ver `espera_dias`."""
        self.ensure_one()
        if not self.carencia_ate:
            return False
        return espera_dias(self.carencia_ate, self.company_id._gz_fuso())

    def _gz_prova_do_codigo(self):
        """A prova da troca confirmada pelo link: para onde o código foi e quando foi digitado."""
        self.ensure_one()
        partes = []
        fuso = self.company_id._gz_fuso()
        for canal, rotulo in (("celular", "celular novo"), ("email", "e-mail novo")):
            momento = self["confirmado_%s_em" % canal]
            if momento:
                local = pytz.UTC.localize(momento).astimezone(fuso)
                partes.append(self.env._("código confirmado no %(r)s às %(h)s de %(d)s",
                                         r=rotulo, h=local.strftime("%H:%M"),
                                         d=local.strftime("%d/%m/%Y")))
        return "; ".join(partes)

    def _gz_avisar_antigo(self, antigo_telefone, antigo_email):
        """A2 / A2e: o aviso ao celular e ao e-mail de ANTES, cada um dizendo o que mudou — sem
        nome, sem o contato novo, sem link (veto `aviso_ao_contato_antigo_com_dados`). Não sai se a
        pessoa não recebe mensagens (falecimento). Devolve o resumo para o registro (sem os
        números: o gestor lê o registro, e o contato antigo é só do administrador)."""
        self.ensure_one()
        if not self.partner_id._gz_recebe_mensagens():
            return self.env._("Sem aviso: a pessoa não recebe mensagens (falecimento informado).")
        unidade = self.company_id
        nome_unidade = unidade._gz_contato_nome_unidade()
        fone = unidade._gz_contato_telefone_unidade() or self.env._("pelo telefone da unidade")
        hoje = fields.Datetime.now().replace(tzinfo=pytz.UTC).astimezone(
            unidade._gz_fuso()).strftime("%d/%m")
        partes = []
        if self.trocou_celular:
            partes.append(self.env._("outro celular") if antigo_telefone
                          else self.env._("um celular"))
        if self.trocou_email:
            partes.append(self.env._("outro e-mail") if antigo_email else self.env._("um e-mail"))
        o_que = self.env._(" e ").join(partes)
        resumo = []
        if antigo_telefone and celular_valido(antigo_telefone):
            texto = self._gz_texto_aviso("whatsapp", o_que, hoje, nome_unidade, fone)
            res = self._gz_whatsapp(celular_formatado(antigo_telefone), texto)
            resumo.append(self.env._("Aviso ao celular anterior: %s",
                                     self.env._("aceito pelo provedor") if res.get("ok")
                                     else self.env._("NÃO aceito")))
        if antigo_email and email_valido(antigo_email):
            texto = self._gz_texto_aviso("email", o_que, hoje, nome_unidade, fone)
            res = self._gz_email(email_valido(antigo_email),
                                 self.env._("Convsul: aviso de troca de contato"), texto)
            resumo.append(self.env._("Aviso ao e-mail anterior: %s",
                                     self.env._("aceito pelo servidor de e-mail")
                                     if res.get("ok") or res.get("fila")
                                     else self.env._("NÃO aceito")))
        return "; ".join(resumo) or self.env._("Sem contato anterior para avisar.")

    def _gz_texto_aviso(self, canal, o_que, data, unidade, fone):
        mudou = (self.trocou_celular if canal == "whatsapp" else self.trocou_email)
        sujeito = self.env._("este número") if canal == "whatsapp" else self.env._("este e-mail")
        tempo = self.env._("usava") if mudou else self.env._("usa")
        # a prova honesta (Q12): o balcão confere o documento; a aprovação do pedido confere o
        # código que o pedido confirmou
        como = self.env._("numa troca feita na recepção da %s, com documento com foto", unidade) \
            if self.como == "presente" else self.env._(
                "na aprovação de um pedido de adesão na %s, com código confirmado no contato "
                "novo", unidade)
        return self.env._(
            "Convsul: o cadastro que %(tempo)s %(sujeito)s passou a usar %(o_que)s hoje (%(data)s), "
            "%(como)s.\n"
            "Se foi você ou alguém da sua família, está tudo certo: nada muda no convênio.\n"
            "Não reconhece esta troca? Avise já a recepção da %(unidade)s: %(fone)s.\n"
            "Se você não tem cadastro na Convsul, ignore esta mensagem.",
            tempo=tempo, sujeito=sujeito, o_que=o_que, data=data, como=como, unidade=unidade,
            fone=fone)

    def _gz_anotar(self):
        """A nota no cadastro: o QUE mudou, o registro, onde, quem e como foi provado — nunca o
        número nem o e-mail (nem o novo: ele vira o antigo na troca seguinte, e a nota é imutável
        e lida por todo interno — CD-2/Q13)."""
        self.ensure_one()
        if self.como == "gestor":
            titulo = self.env._("Celular trocado por telefone fixo") if self.novo_telefone \
                else self.env._("Celular tirado do cadastro")
        elif self.trocou_celular and self.trocou_email:
            titulo = self.env._("Celular e e-mail atualizados")
        elif self.trocou_celular:
            titulo = self.env._("Celular atualizado")
        else:
            titulo = self.env._("E-mail atualizado")
        detalhe = [dict(COMOS).get(self.como, self.como).lower()]
        if self.documento_conferido:
            detalhe.append(self.env._("documento com foto conferido"))
        if self.liberada_por_gestor:
            detalhe.append(self.env._("2ª troca em 90 dias, feita pelo gestor"))
        if self.prova:
            detalhe.append(self.prova)
        corpo = Markup("<p><b>%s</b></p><p>%s</p>") % (
            self.env._("%(t)s — %(n)s, na unidade %(u)s, por %(a)s.", t=titulo, n=self.name,
                       u=self.company_id._gz_contato_nome_unidade(), a=self.autor_id.name),
            "; ".join(detalhe) + ".")
        self.partner_id.sudo().with_context(gz_registro_clinico=True).message_post(
            body=corpo, author_id=self.autor_id.partner_id.id, subtype_xmlid="mail.mt_note")

    # ── Rotinas ───────────────────────────────────────────────────────────────────────────────
    @api.model
    def _gz_cron_expirar(self):
        """A troca que espera há mais de 24 h vence (nada é trocado)."""
        limite = fields.Datetime.now() - timedelta(hours=AGUARDANDO_HORAS)
        vencidas = self.sudo().search([("estado", "=", "aguardando"),
                                       ("iniciada_em", "<", limite)], limit=1000)
        vencidas._gz_finalizar("expirada", MOTIVO_VENCEU)
        return len(vencidas)

    @api.model
    def _gz_cron_expurgar(self):
        """5 anos depois (Q13): o contato inteiro guardado (o anterior, o novo e a evidência do
        envio) sai do registro; quem, quando, onde e como ficam."""
        limite = fields.Datetime.now() - timedelta(days=365 * RETENCAO_ANTIGO_ANOS)
        guardado = Domain.OR([[(campo, "!=", False)] for campo in sorted(CAMPOS_EXPURGO)])
        vencido = Domain("confirmada_em", "<", limite) | (
            Domain("confirmada_em", "=", False) & Domain("iniciada_em", "<", limite))
        alvo = self.sudo().search(guardado & vencido, limit=1000)
        alvo.with_context(**{MARCA_EXPURGO: MARCA}).write(dict.fromkeys(CAMPOS_EXPURGO, False))
        return len(alvo)


class ResCompanyContato(models.Model):
    _inherit = "res.company"

    def _gz_contato_nome_unidade(self):
        """Como a unidade aparece ao associado (a página do link, o aviso). Gancho: a adesão usa o
        nome configurado da unidade."""
        self.ensure_one()
        return self.name or ""

    def _gz_contato_telefone_unidade(self):
        """O telefone da recepção que vai no aviso ao contato antigo ("Avise já a recepção…").
        Gancho: a adesão usa o WhatsApp da recepção da unidade."""
        self.ensure_one()
        return self.phone or ""

    def _gz_contato_responsaveis(self):
        """Quem recebe as tarefas do gestor da unidade (a caixa "Para o gestor"): os gestores
        ativos e internos da unidade; sem nenhum, o administrador. Gancho: a adesão usa os
        responsáveis da unidade.

        Obra 2811 (F2.2, ENG-4): a regra ÚNICA de "quem recebe a tarefa do gestor" — o ciclo do
        contrato inteiro passa por aqui (também os avisos de legado, antes fixos no
        `base.user_admin`). Nunca um usuário inativo ou de portal (`_gz_responsaveis_aptos`),
        mesmo chamada com `active_test=False` no contexto."""
        self.ensure_one()
        grupo = self.env.ref("gz_clinica.group_gestor")
        usuarios = self.env["res.users"].sudo().with_context(active_test=True).search([
            ("share", "=", False), ("company_ids", "in", self.id),
            ("all_group_ids", "in", grupo.id)])
        return self._gz_responsaveis_aptos(usuarios) or self.env.ref("base.user_admin")

    def _gz_recepcao_responsaveis(self):
        """Quem recebe as tarefas da RECEPÇÃO da unidade (correção 1 da obra 0512, REV-1/Q51):
        os usuários internos ativos do papel "Recepção" (`gz_clinica.group_recepcao`, o mesmo de
        `PAPEIS["recepcao"]`) com esta unidade. Sem nenhum, a regra do gestor
        (`_gz_contato_responsaveis`): a tarefa nunca fica sem dono. Mesmo filtro da regra única
        (`_gz_responsaveis_aptos`)."""
        self.ensure_one()
        grupo = self.env.ref("gz_clinica.group_recepcao")
        usuarios = self.env["res.users"].sudo().with_context(active_test=True).search([
            ("share", "=", False), ("company_ids", "in", self.id),
            ("all_group_ids", "in", grupo.id)])
        return self._gz_responsaveis_aptos(usuarios) or self._gz_contato_responsaveis()

    @api.model
    def _gz_responsaveis_aptos(self, usuarios):
        """Os de `usuarios` que podem receber tarefa: ativos e internos (`_is_internal`). O filtro
        da regra única (F2.2) — quem estende `_gz_contato_responsaveis` filtra por aqui."""
        return usuarios.sudo().filtered(lambda u: u.active and u._is_internal())


class ResPartnerContato(models.Model):
    _inherit = "res.partner"

    gz_contato_troca_ids = fields.One2many(
        "gz.clinica.contato.troca", "partner_id", string="Atualizações de contato",
        groups="gz_clinica.group_gestor,base.group_system")
    gz_contato_protegido = fields.Boolean(
        "Contato protegido", compute="_compute_gz_contato_protegido",
        help="Titular: o celular e o e-mail só mudam pelo \"Atualizar contato\".")

    def _compute_gz_contato_protegido(self):
        for parceiro in self:
            parceiro.gz_contato_protegido = bool(parceiro.id) and isinstance(parceiro.id, int) \
                and parceiro._gz_contato_protegido()

    # ── A trava (ENG §2.7) ────────────────────────────────────────────────────────────────────
    def write(self, vals):
        if CAMPOS_CONTATO & set(vals) and not gz_marca(self.env, MARCA_TROCA) \
                and not gz_na_carga_do_modulo(self.env):
            self._gz_contato_conferir_trava(vals)
        return super().write(vals)

    def _gz_contato_conferir_trava(self, vals):
        """Recusa a gravação que MUDA de fato o celular ou o e-mail de contato protegido (o mesmo
        número noutro formato e o e-mail noutra caixa não mudam). Vale em `sudo` e para o
        administrador."""
        for parceiro in self.sudo():
            muda = ("phone" in vals and chave_celular(vals["phone"] or "") != chave_celular(
                parceiro.phone or "")) or ("email" in vals and email_normalizado(
                    vals["email"]) != email_normalizado(parceiro.email))
            if muda and parceiro._gz_contato_protegido():
                raise UserError(self.env._(TEXTO_TRAVA))

    def _gz_contato_sem_rastro(self, campos):
        """Tira `campos` dos valores iniciais que o `mail` guardou, nesta transação, para o
        histórico destes contatos (`mail.thread._track_prepare` os guarda em
        `cr.precommit.data["mail.tracking.res.partner"]` na 1ª gravação; `_mail_track` pula o campo
        que não está lá). Só esses campos: o `_track_discard` do `mail` calaria o histórico de
        todos (o nome que a aprovação mudou junto, por exemplo)."""
        iniciais = self.env.cr.precommit.data.get("mail.tracking.%s" % self._name) or {}
        for parceiro in self:
            valores = iniciais.get(parceiro.id)
            if valores:
                for campo in campos:
                    valores.pop(campo, None)

    def _gz_contato_conferir_juncao(self, origens):
        """"Juntar contatos" do Odoo: `self` é o contato que FICA; `origens`, os que somem (as
        chaves estrangeiras deles — o vínculo de titular, o usuário do portal, o acesso ao
        aplicativo — passam ao `self` por SQL, e o `self` fica com os próprios valores: a trava do
        `write` não vê). Uma regra só (conselho V3, ENG-03): se algum dos contatos tem contrato
        (`_gz_contato_protegido`), só o ADMINISTRADOR junta — ele vê o que cada um tem e decide — e
        o titular que some só se junta a um contato com o MESMO celular e o MESMO e-mail (senão seria
        a troca de contato sem código, sem registro e sem aviso, também para o administrador).
        Quem estende (o falecimento, o pré-cadastro) chama `super()`."""
        self.ensure_one()
        destino = self.sudo()
        protegidos = (origens.sudo() | destino).filtered(lambda p: p._gz_contato_protegido())
        if not protegidos:
            return True
        if not self.env.user.has_group("base.group_system"):
            raise UserError(self.env._(
                "%s tem contrato ou pedido em andamento: contatos assim só o administrador junta.",
                protegidos[0].name))
        for origem in origens.sudo() & protegidos:
            if chave_celular(origem.phone or "") != chave_celular(destino.phone or "") \
                    or email_normalizado(origem.email) != email_normalizado(destino.email):
                raise UserError(self.env._(
                    "%s tem contrato ou pedido em andamento: juntar com um contato de outro celular "
                    "ou e-mail trocaria o contato dele sem prova. Junte no próprio cadastro dele "
                    "(ele é o que fica) ou use antes o \"Atualizar contato\".", origem.name))
        return True

    # ── Ganchos (ENG §2.4) ────────────────────────────────────────────────────────────────────
    def _gz_contato_protegido(self):
        """O contato só muda pela troca provada? Base: tem vínculo de TITULAR ativo ou esperando
        a aprovação. A adesão estende (o contato nascido no pedido é dado do pedido)."""
        self.ensure_one()
        return bool(self.env["gz.clinica.paciente.convenio"].sudo().search_count([
            ("paciente_id", "=", self.id), ("tipo_titularidade", "=", "titular"),
            "|", ("ativo", "=", True), ("aguardando_aprovacao", "=", True)], limit=1))

    def _gz_contato_regras(self, como, unidade, autor):
        """As regras da troca para esta pessoa: `{"impedimento": str, "so_gestor": str, "origem":
        {"ref", "nome"}}`. `impedimento` recusa sempre; `so_gestor` recusa quem não é gestor. Quem
        estende chama `super()` e soma (a área: o "Não fui eu"; a adesão: o que for do pedido).
        Base: falecimento registrado ou informado → só o gestor."""
        self.ensure_one()
        regras = {"impedimento": "", "so_gestor": "", "origem": {"ref": "", "nome": ""}}
        pessoa = self.sudo()
        if pessoa.falecido or pessoa.gz_msg_suspensa_em:
            regras["so_gestor"] = self.env._(TEXTO_FALECIDO)
        return regras

    def _gz_contato_trocado(self, troca):
        """Chamado DEPOIS de gravar o contato novo (o antigo está na troca). Derruba o que é do
        `gz_clinica` e devolve o que caiu (list[str]). Cada módulo dono de credencial estende e
        soma (o app — `paciente_acesso`; a assinatura — a ponte; o pedido — a adesão; a fila de
        lembretes — o WhatsApp da clínica)."""
        self.ensure_one()
        revogados = []
        pessoa = self.sudo()
        # o código do aceite do contrato pendente (foi ao contato antigo)
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        aceites = Vinculo.search([("paciente_id", "=", pessoa.id),
                                  ("aceite_codigo_hash", "!=", False)])
        if aceites:
            aceites.write({"aceite_codigo_hash": False, "aceite_codigo_validade": False})
            revogados.append(self.env._("código do aceite do contrato"))
        usuarios = pessoa.with_context(active_test=False).user_ids
        # o login que é o e-mail ANTERIOR passa ao e-mail novo: todo interno lê o login, e ele
        # ficaria à vista como o contato antigo (CD-2); o expurgo de 5 anos não o alcançaria
        antigo_email = email_normalizado(troca.antigo_email) if troca.trocou_email else ""
        logins = usuarios.filtered(lambda u: antigo_email and email_normalizado(u.login)
                                   == antigo_email)
        if logins and troca.novo_email:
            revogados.append(pessoa._gz_contato_login_segue(usuarios, logins, troca.novo_email))
        # as sessões abertas do portal (e do backend) e o link de redefinição de senha / convite
        if usuarios:
            aparelhos = usuarios._gz_encerrar_sessoes()
            revogados.append(self.env._("sessões abertas no portal (%s aparelho(s) registrado(s))",
                                        aparelhos))
        if pessoa.signup_type:
            pessoa.signup_cancel()
            revogados.append(self.env._("link de redefinição de senha ou convite do portal"))
        return revogados

    def _gz_contato_login_segue(self, usuarios, logins, novo_email):
        """O login que era o e-mail anterior passa ao novo — em UM usuário só (o ativo antes): dois
        com o mesmo login noutra caixa não podem ir os dois ao mesmo login. `usuarios`: todos os da
        pessoa; `logins`: os que têm o e-mail anterior como login. Impede só: um usuário de OUTRA
        pessoa com o e-mail novo (login ou e-mail — criado durante a espera do código), ou um da
        própria pessoa cujo LOGIN já é o novo (um arquivado, por exemplo). Outro usuário da pessoa
        com outro login não impede (o e-mail do contato dele já é o novo). Nem o banco recusando o
        login repetido numa corrida derruba a página pública. Grava com a chave própria
        `MARCA_LOGIN_TROCA`: sem o "Security Update: Login Changed" do Odoo (`contato_acesso.py`).
        Devolve a linha do registro (`revogados`)."""
        nao_mudou = self.env._("login do portal: NÃO mudou (o e-mail novo já é de outro usuário; "
                               "confira com o administrador)")
        alvo = logins.sorted(lambda u: (not u.active, u.id))[:1]
        novo = email_normalizado(novo_email)
        de_outros = canais.usuarios_do_email(self.env, novo_email) - usuarios
        mesmo_login = (usuarios - alvo).filtered(lambda u: email_normalizado(u.login) == novo)
        if de_outros or mesmo_login:
            return nao_mudou
        try:
            with self.env.cr.savepoint():
                alvo.with_context(**{MARCA_LOGIN_TROCA: MARCA}).write({"login": novo_email})
                alvo.flush_recordset(["login"])
        except (pg_errors.UniqueViolation, ValidationError):
            # o banco (corrida) ou a regra de login único (`website`) recusou o login repetido
            return nao_mudou
        return self.env._("login do portal: passou ao e-mail novo")

    # ── API (ENG §2.2; PLANO §3.1) ────────────────────────────────────────────────────────────
    def _gz_atualizar_contato(self, celular=None, email=None, autor=None, unidade=None,
                              como="presente", documento_conferido=False, prova=None):
        """A troca de contato — a ÚNICA porta. `celular`/`email`: o novo (None ou vazio = não muda;
        tirar contato não é troca). `autor`: `res.users`; `unidade`: `res.company` onde acontece.
        `como`: "presente" (a pessoa no balcão, documento original conferido — `documento_conferido`
        obrigatório) ou "aprovacao" (exige `prova`). `prova`: o dict do servidor (`{"ref", "nome",
        "texto", "celular", "email"}`, montado pela adesão) — aplica na hora.

        Sem `prova`: manda link + código a cada canal que muda e devolve a troca `aguardando`; se
        um canal não levou, a troca é cancelada e sobe `UserError` com o motivo. Recusas:
        `UserError` com o texto para a tela. A troca volta no ambiente de quem chamou (sem a marca
        da troca): leia a troca em `sudo` (a ACL dela é só gestor e administrador)."""
        self.ensure_one()
        if como not in dict(COMOS):
            raise ValueError("como inválido: %r" % (como,))
        if not autor or not unidade:
            raise ValueError("autor e unidade são obrigatórios")
        autor.ensure_one()
        unidade.ensure_one()
        if como == "aprovacao" and not prova:
            raise ValueError("a aprovação exige a prova do pedido")
        Troca = self.env["gz.clinica.contato.troca"].sudo().with_context(**{MARCA_TROCA: MARCA})
        parceiro = self.sudo()
        self.env.cr.execute("SELECT id FROM res_partner WHERE id = %s FOR NO KEY UPDATE",
                            (parceiro.id,))
        parceiro.invalidate_recordset(["phone", "email"])
        novo = parceiro._gz_contato_novo(celular, email)
        if prova:
            parceiro._gz_contato_conferir_prova(prova, novo)
        # a troca que esperava: a nova a substitui
        Troca.search([("partner_id", "=", parceiro.id), ("estado", "=", "aguardando")]
                     )._gz_finalizar("cancelada", MOTIVO_SUBSTITUIDA)
        regras = parceiro._gz_contato_regras(como, unidade, autor)
        eh_gestor = _autor_gestor(autor)
        if regras.get("impedimento"):
            raise UserError(regras["impedimento"])
        if regras.get("so_gestor") and not eh_gestor:
            raise UserError(regras["so_gestor"])
        if como == "presente" and not documento_conferido:
            raise UserError(self.env._(TEXTO_DOCUMENTO))
        liberada = False
        recente = parceiro._gz_contato_trocas_recentes()[:1]
        if recente:
            if not eh_gestor:
                raise UserError(parceiro._gz_texto_90_dias(recente, unidade))
            liberada = True
        aviso = parceiro._gz_celular_conferir(novo["celular"]) if novo["celular"] else ""
        if novo["email"]:
            parceiro._gz_email_conferir(novo["email"])
        troca = Troca.create({
            "partner_id": parceiro.id, "company_id": unidade.id, "como": como,
            "autor_id": autor.id, "documento_conferido": bool(documento_conferido),
            **parceiro._gz_contato_origem(prova, regras),
            "trocou_celular": bool(novo["celular"]), "trocou_email": bool(novo["email"]),
            "novo_telefone": celular_formatado(novo["celular"]) if novo["celular"] else False,
            "novo_email": novo["email"] or False,
            "liberada_por_gestor": liberada, "compartilhado": aviso or False,
        })
        if prova:
            agora = fields.Datetime.now()
            troca.write({"confirmado_celular_em": agora if novo["celular"] else False,
                         "confirmado_email_em": agora if novo["email"] else False})
            troca._gz_aplicar(prova=prova.get("texto") or "")
            return troca.with_env(self.env)
        teto = troca._gz_conferir_teto_destino()
        if teto:
            raise UserError(teto)
        envio = troca._gz_enviar_codigos()
        if not envio["ok"]:
            troca._gz_finalizar("cancelada", envio["erro"])
            raise UserError(envio["erro"])
        # no ambiente de quem chamou, SEM a marca da troca: com ela, `troca.partner_id.write(...)`
        # de quem chama furaria a trava
        return troca.with_env(self.env)

    def _gz_tirar_celular(self, autor, unidade, motivo, fixo=None):
        """O GESTOR tira o celular do titular — o número não é mais da pessoa (reaproveitado pela
        operadora, de outra pessoa) — ou o troca por um telefone FIXO (o idoso que só tem fixo).
        Conselho V3, BUG-02. Sem código: tirar um canal não abre caminho para ninguém receber os
        códigos, e o fixo não recebe WhatsApp. Grava pela porta da troca (o registro imutável
        `como="gestor"`, com o motivo, a nota no cadastro e os ganchos `_gz_contato_trocado`: o
        que tinha ido ao número tirado cai e a fila de lembretes deixa de ir a ele), sem a espera
        de 7 dias, sem o aviso ao número tirado e sem contar nos 90 dias. Devolve a troca (no
        ambiente de quem chamou). Recusas: `UserError` com o texto para a tela."""
        self.ensure_one()
        if not autor or not unidade:
            raise ValueError("autor e unidade são obrigatórios")
        if not _autor_gestor(autor):
            raise AccessError(self.env._("Tirar o celular do cadastro é do gestor da unidade."))
        motivo = " ".join((motivo or "").split())
        if not motivo:
            raise UserError(self.env._("Escreva o motivo (por que o número não é mais da pessoa)."))
        parceiro = self.sudo()
        self.env.cr.execute("SELECT id FROM res_partner WHERE id = %s FOR NO KEY UPDATE",
                            (parceiro.id,))
        parceiro.invalidate_recordset(["phone", "email"])
        novo = False
        if fixo and str(fixo).strip():
            if celular_valido(fixo):
                raise UserError(self.env._(
                    "Este número é celular: use \"Celular novo\" (o código vai a ele)."))
            novo = fixo_formatado(fixo)
            if not novo:
                raise UserError(self.env._(
                    "Confira o telefone fixo: DDD e 8 dígitos, como (48) 3433-1234."))
            if chave_celular(novo) == chave_celular(parceiro.phone or ""):
                raise UserError(self.env._(TEXTO_MESMO_CELULAR))
        elif not parceiro.phone:
            raise UserError(self.env._("Este cadastro já está sem celular."))
        Troca = self.env["gz.clinica.contato.troca"].sudo().with_context(**{MARCA_TROCA: MARCA})
        Troca.search([("partner_id", "=", parceiro.id), ("estado", "=", "aguardando")]
                     )._gz_finalizar("cancelada", MOTIVO_SUBSTITUIDA)
        troca = Troca.create({
            "partner_id": parceiro.id, "company_id": unidade.id, "como": "gestor",
            "autor_id": autor.id, **parceiro._gz_contato_origem(None, {}),
            "trocou_celular": True, "trocou_email": False, "novo_telefone": novo,
            "confirmado_celular_em": fields.Datetime.now(),
        })
        troca._gz_aplicar(prova=self.env._("Sem código, pelo gestor. Motivo: %s", motivo))
        return troca.with_env(self.env)

    def _gz_contato_unidade_do_titular(self):
        """A unidade do vínculo de TITULAR ativo (a filial que atende o convênio — BUG-07): é
        onde a troca acontece para o associado (o aviso e a espera citam a unidade). Sem ela, a
        empresa ativa de quem opera."""
        self.ensure_one()
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", self.id), ("tipo_titularidade", "=", "titular"),
            "|", ("ativo", "=", True), ("aguardando_aprovacao", "=", True)],
            order="ativo desc, id desc", limit=1)
        return vinculo.convenio_id.convenio_company_id or self.env.company

    def _gz_contato_origem(self, prova, regras):
        """`{"origem", "origem_ref"}` do registro. A origem: a que quem chamou DISSE
        (`gz_contato_origem` no contexto do servidor: "Gestão de Contratos", "Odoo", "Troca de
        celular confirmada") vale sobre a derivada — a aprovação pela prova ("Aprovação AUT/…"),
        depois o gancho das regras, por fim "Odoo". A referência: a da prova, ou a das regras (a
        prova em si fica no campo `prova`)."""
        origem = regras.get("origem") or {}
        derivada = self.env._("Aprovação %s", prova["nome"]) if prova and prova.get("nome") \
            else origem.get("nome")
        return {"origem": self.env.context.get("gz_contato_origem") or derivada
                or self.env._("Odoo"),
                "origem_ref": (prova or {}).get("ref") or origem.get("ref") or False}

    def _gz_contato_novo(self, celular, email):
        """`{"celular": "<11 dígitos>"|None, "email": "<e-mail>"|None}` — só o que MUDA de fato."""
        self.ensure_one()
        cel_digitado = (celular or "").strip() if isinstance(celular, str) else celular
        email_digitado = (email or "").strip() if isinstance(email, str) else email
        if not cel_digitado and not email_digitado:
            raise UserError(self.env._(TEXTO_PREENCHA))
        novo = {"celular": None, "email": None}
        recusas = []
        if cel_digitado:
            digitos = celular_valido(cel_digitado)
            if not digitos:
                raise UserError(self.env._(TEXTO_FIXO if fixo_valido(cel_digitado)
                                           else TEXTO_CELULAR))
            if chave_celular(digitos) == chave_celular(self.phone or ""):
                recusas.append(TEXTO_MESMO_CELULAR)
            else:
                novo["celular"] = digitos
        if email_digitado:
            valido = email_valido(email_digitado)
            if not valido:
                raise UserError(self.env._(TEXTO_EMAIL))
            if valido == email_normalizado(self.email):
                recusas.append(TEXTO_MESMO_EMAIL)
            else:
                novo["email"] = valido
        if not novo["celular"] and not novo["email"]:
            raise UserError(self.env._(recusas[0]))
        return novo

    def _gz_contato_conferir_prova(self, prova, novo):
        """A prova tem de cobrir exatamente o que muda (senão é erro de quem chama)."""
        if not isinstance(prova, dict):
            raise ValueError("prova: dict do servidor")
        if novo["celular"] and chave_celular(prova.get("celular") or "") != chave_celular(
                novo["celular"]):
            raise ValueError("a prova não é deste celular")
        if novo["email"] and email_normalizado(prova.get("email")) != novo["email"]:
            raise ValueError("a prova não é deste e-mail")

    def _gz_contato_trocas_recentes(self):
        """As trocas confirmadas nos últimos 90 dias, da mais recente para a mais antiga (celular e
        e-mail no mesmo atendimento são UMA troca). O celular tirado pelo gestor (BUG-02) não conta:
        a pessoa que volta ao balcão com o celular novo troca pela recepção (o A7 do levantamento de
        11/11/2026 pedia contar; o dono recusou — clínica pequena, a recepção resolve na hora)."""
        self.ensure_one()
        desde = fields.Datetime.now() - timedelta(days=JANELA_TROCAS_DIAS)
        return self.env["gz.clinica.contato.troca"].sudo().search([
            ("partner_id", "=", self.id), ("estado", "=", "confirmada"),
            ("como", "!=", "gestor"), ("confirmada_em", ">=", desde)],
            order="confirmada_em desc, id desc")

    def _gz_texto_90_dias(self, recente, unidade):
        fuso = unidade._gz_fuso()
        quando = pytz.UTC.localize(recente.confirmada_em).astimezone(fuso)
        dias = (fields.Datetime.now() - recente.confirmada_em).days
        return self.env._(
            "%(nome)s já trocou o contato em %(data)s (há %(dias)s dias). Outra troca em menos de "
            "90 dias fica com o gestor.", nome=primeiro_nome(self.name) or self.env._("Esta pessoa"),
            data=quando.strftime("%d/%m"), dias=dias)

    def _gz_contato_situacao(self, unidade, autor=None):
        """O que as telas mostram: `{"protegido", "telefone", "email", "regras", "carencia_ate",
        "ultima_troca" {"em", "unidade", "como"}|False, "trocas_90d", "pendente"
        {"troca_id", "nome", "canais_faltando", "expira_em"}|False}`."""
        self.ensure_one()
        pessoa = self.sudo()
        recentes = pessoa._gz_contato_trocas_recentes()
        ultima = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", pessoa.id), ("estado", "=", "confirmada")],
            order="confirmada_em desc, id desc", limit=1)
        pendente = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", pessoa.id), ("estado", "=", "aguardando")], limit=1)
        return {
            "protegido": pessoa._gz_contato_protegido(),
            "telefone": pessoa.phone or "",
            "email": pessoa.email or "",
            "regras": pessoa._gz_contato_regras("presente", unidade, autor),
            "carencia_ate": pessoa._gz_contato_carencia_ate(),
            "ultima_troca": {"em": ultima.confirmada_em, "unidade": ultima.company_id,
                             "como": ultima.como} if ultima else False,
            "trocas_90d": len(recentes),
            "pendente": {"troca_id": pendente.id, "nome": pendente.name,
                         "canais_faltando": pendente._gz_canais_faltando(),
                         "expira_em": pendente.codigo_validade} if pendente else False,
        }

    # ── Espera de segurança de 7 dias (Q10; a palavra "carência" nunca vai a texto) ──────────
    def _gz_contato_troca_em_espera(self):
        """A troca confirmada cuja espera de 7 dias ainda vale (a de espera mais longa), em
        `sudo`; vazia se não há espera."""
        self.ensure_one()
        return self.env["gz.clinica.contato.troca"].sudo().search([
            ("partner_id", "=", self.id), ("estado", "=", "confirmada"),
            ("carencia_ate", ">", fields.Datetime.now())], order="carencia_ate desc", limit=1)

    def _gz_contato_carencia_ate(self):
        """O primeiro INSTANTE livre depois da espera de 7 dias (Datetime UTC: 00:00 local do 8º
        dia) — ou False. Para mostrar em tela, use `_gz_contato_espera_dias`."""
        return self._gz_contato_troca_em_espera().carencia_ate or False

    def _gz_contato_espera_dias(self):
        """A espera de 7 dias em DIAS, no fuso da unidade da troca: `{"ultimo_dia": date (o último
        dia de espera), "dia_livre": date (o 1º dia livre)}` — ou False sem espera. É o que as
        telas mostram: K1 "Até {ultimo_dia}", A7 "A partir de {dia_livre}"."""
        troca = self._gz_contato_troca_em_espera()
        return troca._gz_espera_dias() if troca else False

    def _gz_contato_conferir_carencia(self, acao, publico=False):
        """`UserError` se a ação pedida à distância cai na espera de 7 dias depois de uma troca de
        contato; senão True. `acao` ∈ `ACOES_CARENCIA` (cancelar, acesso). Quem chama só chama
        para o pedido À DISTÂNCIA: a equipe no balcão não espera (BUG-03). `publico=True`: o texto
        da página pública (A7); senão, o da equipe (K1). Nenhum dos dois diz "carência" (PRD-3)."""
        self.ensure_one()
        if acao not in ACOES_CARENCIA:
            raise ValueError("ação desconhecida: %r" % (acao,))
        ate = self._gz_contato_carencia_ate()
        if not ate:
            return True
        raise UserError(self._gz_contato_texto_carencia(acao, ate, publico=publico))

    def _gz_contato_texto_carencia(self, acao, ate, publico=False):
        self.ensure_one()
        troca = self.env["gz.clinica.contato.troca"].sudo().search([
            ("partner_id", "=", self.id), ("estado", "=", "confirmada"),
            ("carencia_ate", "=", ate)], limit=1)
        unidade = troca.company_id or self.env.company
        fuso = unidade._gz_fuso()
        dias = espera_dias(ate, fuso)
        acao_texto = self.env._(ACOES_CARENCIA[acao])
        if publico:
            return self.env._(
                "Por segurança, isto agora é na recepção. Nos 7 dias depois de uma troca de "
                "celular ou e-mail, %(acao)s fica só na recepção da %(unidade)s, com documento com "
                "foto. A partir de %(livre)s, dá para fazer por aqui de novo. Não foi você que "
                "trocou o contato? Avise já a recepção: %(fone)s.",
                acao=acao_texto, unidade=unidade._gz_contato_nome_unidade(),
                livre=dias["dia_livre"].strftime("%d/%m"),
                fone=unidade._gz_contato_telefone_unidade()
                or self.env._("pelo telefone da unidade"))
        trocado = pytz.UTC.localize(troca.confirmada_em).astimezone(fuso).date() \
            if troca.confirmada_em else dias["ultimo_dia"] - timedelta(days=CARENCIA_DIAS)
        return self.env._(
            "O contato de %(nome)s foi atualizado em %(em)s. Até %(ate)s, %(acao)s só aqui no "
            "balcão, com a pessoa presente.",
            nome=primeiro_nome(self.name) or self.env._("esta pessoa"),
            em=trocado.strftime("%d/%m"), ate=dias["ultimo_dia"].strftime("%d/%m"),
            acao=acao_texto)

    # ── O contato novo: celular compartilhado e contato da equipe (Q3, SEG-3) ─────────────────
    def _gz_celular_conferir(self, celular):
        """O aviso (não bloqueia) quando o celular também é de outro contato ("Este celular também
        é usado por Maria. Pode seguir se for da mesma família.") ou ""; `UserError` se é de alguém
        da equipe (usuário interno ou da área) que não é esta pessoa (R2-M1, SEG-3).

        `self` vazio vale (o site e o balcão conferem o número digitado antes de existir a pessoa):
        ninguém é "a própria pessoa"."""
        if len(self) > 1:
            raise ValueError("_gz_celular_conferir: uma pessoa ou nenhuma")
        # o contato do usuário da própria pessoa (o funcionário titular, mesmo CPF — BUG-04) não
        # é "outro dono"
        donos = (self._gz_donos_do_celular(celular) - self).filtered(
            lambda p: not self._gz_mesma_pessoa(p))
        equipe = donos.with_context(active_test=False).user_ids.filtered(
            lambda u: u._gz_contato_da_equipe())
        if equipe.partner_id - self:
            raise UserError(self.env._(TEXTO_CELULAR_EQUIPE))
        if not donos:
            return ""
        nomes = [primeiro_nome(dono.name) for dono in donos[:3] if primeiro_nome(dono.name)]
        if not nomes:
            return self.env._("Este celular também está em outro cadastro. Pode seguir se for da "
                              "mesma família.")
        return self.env._("Este celular também é usado por %s. Pode seguir se for da mesma "
                          "família.", ", ".join(nomes))

    @api.model
    def _gz_donos_do_celular(self, celular):
        """Os contatos ATIVOS com este celular (o mesmo número, com ou sem o 9 e o 55) e os de
        qualquer usuário, ativo ou não (a regra de `contrato_dependentes._gz_donos_do_celular`,
        movida para o núcleo)."""
        chave = chave_celular(celular)
        Partner = self.env["res.partner"].sudo()
        if len(chave) < 12:
            return Partner.browse()
        Partner.flush_model(["phone", "active"])
        self.env.cr.execute(
            "SELECT id, phone FROM res_partner WHERE phone IS NOT NULL "
            "AND right(regexp_replace(phone, '[^0-9]', '', 'g'), 8) = %s", (chave[-8:],))
        linhas = [(pid, fone) for pid, fone in self.env.cr.fetchall()
                  if chave_celular(fone) == chave]
        ids = {pid for pid, _fone in linhas}
        todos = Partner.with_context(active_test=False).browse(sorted(ids))
        ativos = todos.filtered("active")
        usuarios = self.env["res.users"].sudo().with_context(active_test=False).search(
            [("partner_id", "in", todos.ids)]) if todos else self.env["res.users"]
        return ativos | usuarios.partner_id

    def _gz_email_conferir(self, email):
        """`UserError` se o e-mail novo é de um usuário do sistema que não é esta pessoa (a regra
        de `codigo_dois_canais.email_da_pessoa`). `self` vazio vale (antes de existir a pessoa)."""
        if len(self) > 1:
            raise ValueError("_gz_email_conferir: uma pessoa ou nenhuma")
        usuarios = canais.usuarios_do_email(self.env, email)
        if usuarios.filtered(lambda u: not self._gz_mesma_pessoa(u.partner_id)):
            raise UserError(self.env._(TEXTO_EMAIL_EQUIPE))
        return True

    def _gz_mesma_pessoa(self, outro):
        """`outro` (o contato de um usuário) é esta mesma pessoa? O próprio cadastro, ou outro
        cadastro com o MESMO CPF válido — o funcionário que é titular tem o contato do usuário e o
        cadastro de paciente separados (conselho V3, BUG-04). `self` vazio: ninguém é."""
        if not self or not outro:
            return False
        if outro == self:
            return True
        cpf = so_digitos(self.sudo().vat)
        return bool(cpf_valido(cpf)) and so_digitos(outro.sudo().vat) == cpf

    # ── Botão do backend ──────────────────────────────────────────────────────────────────────
    def action_gz_atualizar_contato(self):
        """Abre o "Atualizar contato" (gestor ou administrador)."""
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(("admin",),
                                                            "action_gz_atualizar_contato")
        self.check_access("read")
        return {
            "type": "ir.actions.act_window", "res_model": "gz.clinica.contato.wizard",
            "view_mode": "form", "target": "new", "name": self.env._("Atualizar contato"),
            "context": {"default_partner_id": self.id},
        }


class BasePartnerMergeContato(models.TransientModel):
    """"Juntar contatos" (o assistente do Odoo, `base_partner_merge.py`): o `_merge` move por SQL
    todas as chaves estrangeiras das origens (`_update_foreign_keys`) e só depois grava os valores
    no destino. A conferência vem ANTES de mover (ENG §2.7: o merge é uma das portas da trava)."""

    _inherit = "base.partner.merge.automatic.wizard"

    def _update_foreign_keys(self, src_partners, dst_partner):
        # no ambiente do ASSISTENTE (quem está juntando): o destino pode vir de outro ambiente, e a
        # regra pergunta pelo usuário (ENG-03: só o administrador junta contato com contrato)
        dst_partner.with_env(self.env)._gz_contato_conferir_juncao(src_partners.with_env(self.env))
        return super()._update_foreign_keys(src_partners, dst_partner)

# -*- coding: utf-8 -*-
"""Funil curto do autoatendimento (FM2, pacote 2110a, 21/10/2026).

Decisões do dono (21/10/2026; `decisao_m.md`): "assinar primeiro, fotos depois", "um código só"
(o celular confirmado no início vale para a assinatura na mesma sessão, 30 minutos, "desde que não
percamos o valor jurídico da assinatura"), selfie desligada por padrão, cartão de preço por
unidade e ~5 telas até assinar. A página (`gz_adesao.js`) desenha; as regras ficam aqui:

* **Cartão de preço** (`res.company.gz_adesao_cartao_preco`): o texto da tela de entrada, com
  `{valor_titular}` e `{valor_dependente}` (os valores do convênio escolhido, que são os que o
  plano usa: `res.partner.valor_mensalidade`/`valor_dependente` no `gz_clinica`) e `{plano}` (o
  nome do plano comercial vigente, `gz.clinica.plano.comercial.gz_vigente`). Variável
  desconhecida é recusada ao salvar. Em branco: o padrão.
* **Pedir selfie** (`res.company.gz_adesao_pedir_selfie`, padrão DESLIGADO): desligada, a selfie
  não é exigida em lugar nenhum (`_gz_fotos_exigidas`: site, página de documentos, "o que falta",
  aprovação, lembretes); o pedido antigo que já tem a selfie continua mostrando.
* **Sessão da assinatura** (condição jurídica 1): o código confirmado NESTE navegador grava no
  pedido `autenticado_em` e a impressão de um segredo que fica só na sessão do navegador (cookie
  `httpOnly` do Odoo) com o aparelho (`User-Agent`). Vale `JANELA_AUTENTICACAO_MIN` minutos e só
  para o pedido e o navegador onde o código foi digitado; outro aparelho, a retomada pelo link e a
  janela vencida pedem o código de novo (o de ver/alterar o pedido, no celular do pedido).
* **Assinar** (condição 2): a página mostra o resumo, o contrato completo (`/adesao/termo`) e o
  "Li e concordo"; o botão "Assinar como <nome> (CPF mascarado)" chama a API do `gz_sign`
  (`gz.sign.request._gz_assinar_por_autenticacao_previa`, FM1) com a evidência da sessão. O
  `gz_sign` confere de novo (janela, signatário, CPF, celular) e imprime a trilha no PDF.
* **Cópia imediata** (condição 4): assinado assim, o PDF vai ao associado pelo WhatsApp (momento
  `termo_copia`, pela fila e na hora) com "Não foi você?".
* **Fotos depois**: com o termo assinado, a página pede a conta de luz e o documento com foto
  (`/adesao/api/fotos`): [Enviar agora], [Enviar depois] (os lembretes de sempre) ou [Levo na
  recepção] (a equipe usa "Capturar" no balcão; os lembretes param). A aprovação continua exigindo
  os documentos. O estágio "Assinado — aguardando documentos" aparece no CRM e em "Contratos
  parados".
* **Medição do funil**: `funil_marcas` guarda o horário em que o pedido chegou a cada etapa (só a
  primeira vez; nenhum dado pessoal) e `funil_etapa` a mais avançada; a visão
  `gz.clinica.adesao.funil.tela` conta quantos chegaram a cada etapa.

FN5 (2110b): o envio da T4 com a página indo para "Revise e assine" (`CONTEXTO_REVISAR`) marca a
`t5` ANTES de registrar o "recebido" — ele já nasce esperando a pessoa na página e não dispara a
rotina à toa (`_gz_programar_aviso_titular`). E nenhum padrão (`ir.default` pessoal ou
`default_*` do contexto) preenche os campos do servidor num pedido novo (`default_get`).
"""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from odoo import api, fields, models, tools
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_sign.models.gz_sign_codigo_canais import gz_mascarar_email
from odoo.addons.whatsapp_mkt.models.wl_provider import modo_restrito

from .adesao import so_digitos
from .edicao import ESTADOS_ABERTOS
from .mensagens import CHAVE_DOCUMENTOS_DEPOIS, _juntar, gz_adesao_formatar
from .pagina_parados import _variavel_desconhecida

_logger = logging.getLogger(__name__)

#: a confirmação do celular na página vale para assinar por isto (condição jurídica 1)
JANELA_AUTENTICACAO_MIN = 30
#: variáveis do cartão de preço
VARIAVEIS_CARTAO = ("valor_titular", "valor_dependente", "plano")
#: o exemplo do dono (21/10/2026), com o valor do convênio no lugar do número
CARTAO_PADRAO = ("{valor_dependente}/mês na conta de luz por dependente. Sem carência para "
                 "consultas e exames. Inclua quantos dependentes quiser.")
#: as etapas do funil, na ordem (a chave vai em `funil_marcas`)
ETAPAS_FUNIL = [
    ("t1", "1. Entrada (cidade e preço)"),
    ("t2", "2. CPF e celular"),
    ("codigo", "3. Código confirmado"),
    ("t3", "4. Seus dados"),
    ("t4", "5. Dependentes"),
    ("t5", "6. Revisar e assinar"),
    ("assinado", "7. Assinado"),
    ("t6", "8. Fotos dos documentos"),
    ("documentos", "9. Documentos completos"),
    ("aprovado", "10. Aprovado pela equipe"),
]
ORDEM_FUNIL = {chave: posicao for posicao, (chave, _rotulo) in enumerate(ETAPAS_FUNIL)}
#: as etapas que a PÁGINA pode marcar (as outras, só o servidor, no fato)
ETAPAS_DA_PAGINA = ("t3", "t4", "t5", "t6")
#: FN5 (2110b): o envio da T4 em que a página vai para "Revise e assine" (o `revisar` do
#: `/adesao/api/enviar`) — a marca `t5` é gravada antes do "recebido"
CONTEXTO_REVISAR = "gz_adesao_revisar"
#: a escolha da tela das fotos
#: FN4 (2110b; N-I2 da auditoria de segurança): os campos que SÓ o servidor grava (a prova da
#: sessão da assinatura, a medição do funil, a escolha da tela das fotos e os carimbos do envio e
#: da assinatura) — sempre em `sudo`, nos fatos. A equipe não os grava por RPC (`write`).
CAMPOS_DO_SERVIDOR = ("autenticado_em", "autenticacao_hash", "autenticacao_final", "funil_marcas",
                      "docs_escolha", "docs_escolha_em", "aceite_em", "assinada_em",
                      "primeiro_envio_em",
                      # FP1 (H3, A8): o "Não tem e-mail" dispensa o e-mail no envio — só o servidor
                      "t_sem_email_motivo",
                      # obra 0811 (item 13): o "Número errado" é marcado só pelo servidor
                      # (`_gz_marcar_numero_errado`) — por RPC, a equipe destravaria o número
                      "numero_errado_chave", "numero_errado_em", "numero_errado_por_id")
ESCOLHAS_DOCUMENTOS = [("agora", "Enviar agora"), ("depois", "Enviar depois"),
                       ("recepcao", "Levo na recepção")]
#: FN4 (2110b): o que a pessoa LEVA à recepção por foto que falta — o verso do RG e a selfie são
#: o documento com foto (a recepção confere o documento e tira a foto no balcão)
LEVAR_NA_RECEPCAO = {"foto_conta": "a conta de luz", "foto_documento": "o documento com foto",
                     "foto_documento_verso": "o documento com foto",
                     "foto_selfie": "o documento com foto"}


def formatar_reais(valor):
    """"R$ 36" (inteiro) ou "R$ 36,50"; vazio sem valor."""
    if not valor:
        return ""
    if float(valor).is_integer():
        return "R$ %s" % "{:,.0f}".format(valor).replace(",", ".")
    return "R$ %s" % "{:,.2f}".format(valor).replace(",", "X").replace(".", ",").replace("X", ".")


def mascarar_cpf(cpf):
    """"***.982.247-**" — o meio do CPF, como a verificação pública do gz_sign mostra."""
    digitos = so_digitos(cpf)
    if len(digitos) != 11:
        return ""
    return "***.%s.%s-**" % (digitos[3:6], digitos[6:9])


class ResCompanyFunilCurto(models.Model):
    _inherit = "res.company"

    gz_adesao_pedir_selfie = fields.Boolean(
        "Pedir selfie no autoatendimento", default=False,
        help="Ligado: o autoatendimento pede a selfie junto da conta de luz e do documento, e a "
             "aprovação a exige. Desligado (padrão): a selfie não é pedida em lugar nenhum; o "
             "pedido antigo que já tem a selfie continua mostrando.")
    gz_adesao_cartao_preco = fields.Text(
        "Cartão de preço (tela de entrada)", default=CARTAO_PADRAO,
        help="O texto do cartão da primeira tela do autoatendimento desta unidade. Variáveis: "
             "{valor_dependente} e {valor_titular} (os valores do convênio escolhido) e {plano} "
             "(o nome do plano vigente). Em branco: o texto padrão.")

    @api.constrains("gz_adesao_cartao_preco")
    def _check_gz_adesao_cartao_preco(self):
        """Variável desconhecida é recusada ao salvar, como nas Mensagens ao associado."""
        for empresa in self:
            _variavel_desconhecida(self.env, empresa.gz_adesao_cartao_preco, VARIAVEIS_CARTAO)

    def _gz_adesao_cartao(self, convenio):
        """O texto do cartão de preço desta unidade para `convenio` (já formatado), ou ""."""
        self.ensure_one()
        texto = (self.sudo().gz_adesao_cartao_preco or "").strip() or CARTAO_PADRAO
        convenio = convenio.sudo() if convenio else convenio
        plano = self.env["gz.clinica.plano.comercial"].sudo().gz_vigente(convenio) \
            if convenio else self.env["gz.clinica.plano.comercial"]
        valores = {
            "valor_titular": formatar_reais(convenio.valor_mensalidade) if convenio else "",
            "valor_dependente": formatar_reais(convenio.valor_dependente) if convenio else "",
            "plano": plano.name or "",
        }
        return " ".join(gz_adesao_formatar(texto, valores).split()).strip()


class ResConfigSettingsFunilCurto(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_pedir_selfie = fields.Boolean(
        related="company_id.gz_adesao_pedir_selfie", readonly=False)
    gz_adesao_cartao_preco = fields.Text(
        related="company_id.gz_adesao_cartao_preco", readonly=False)


class GzClinicaAdesaoFunilCurto(models.Model):
    _inherit = "gz.clinica.adesao"

    autenticado_em = fields.Datetime(
        "Celular confirmado na página em", readonly=True, copy=False,
        help="Quando o código foi digitado na página (o navegador que digitou pode assinar sem "
             "outro código por 30 minutos).")
    autenticacao_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    autenticacao_final = fields.Char(
        "Código da sessão enviado para", readonly=True, copy=False,
        help="Os 4 últimos dígitos do celular que recebeu o código digitado na página.")
    docs_escolha = fields.Selection(
        ESCOLHAS_DOCUMENTOS, "Documentos: o que a pessoa escolheu", readonly=True, copy=False,
        help="Na tela das fotos, depois de assinar: enviar agora, enviar depois (pelo link dos "
             "lembretes) ou levar na recepção (a equipe usa \"Capturar\" no balcão).")
    docs_escolha_em = fields.Datetime("Escolhido em", readonly=True, copy=False)
    funil_marcas = fields.Json(
        readonly=True, copy=False,
        help="Quando o pedido chegou a cada etapa do funil (só a primeira vez).")
    funil_etapa = fields.Selection(
        ETAPAS_FUNIL, "Etapa mais avançada", compute="_compute_funil_etapa", store=True,
        index=True, help="A etapa mais avançada do funil a que o pedido chegou.")
    gz_pedir_selfie = fields.Boolean(
        "Selfie pedida nesta unidade", compute="_compute_gz_pedir_selfie",
        help="A chave \"Pedir selfie\" da unidade do pedido.")

    def write(self, vals):
        """FN4 (N-I2): fora de `sudo`, ninguém da equipe grava os campos do servidor
        (`CAMPOS_DO_SERVIDOR`) — eram só `readonly` na tela, e a recepção gravava por RPC, por
        exemplo, o horário em que o celular foi confirmado (esticava a sessão aberta da pessoa). A
        mesma trava das fotos do pedido (`captura_balcao.write`); o administrador continua
        podendo."""
        if (self and not self.env.su and set(CAMPOS_DO_SERVIDOR) & set(vals)
                and not self.env.user.has_group("base.group_system")):
            raise AccessError(self.env._(
                "Estes dados do pedido são gravados só pelo sistema, no momento em que acontecem "
                "(confirmação do celular, assinatura, envio, escolha dos documentos)."))
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        """FN5 (2110b; N4-I1 da auditoria de segurança): os campos do servidor
        (`CAMPOS_DO_SERVIDOR`) nunca vêm de um padrão — nem do `ir.default` pessoal de quem está
        logado (o site cria o pedido em `sudo` com o uid de quem está na página), nem de um
        `default_*` do contexto. Só o servidor os grava, no fato."""
        return super().default_get([campo for campo in campos if campo not in CAMPOS_DO_SERVIDOR])

    def _gz_programar_aviso_titular(self):
        """FN5 (2110b): a página vai para "Revise e assine" (`CONTEXTO_REVISAR`, o envio da T4 do
        funil curto) — a marca `t5` vai ANTES do "recebido": ele nasce esperando a pessoa na
        página (`_gz_espera_na_pagina`), sem disparar a rotina para ela adiar ao mesmo tempo em
        que a assinatura o descarta. A mesma condição da marca no controlador (há termo para
        assinar agora)."""
        if self.env.context.get(CONTEXTO_REVISAR):
            for rec in self.sudo():
                if rec.estado in ESTADOS_ABERTOS and not rec._gz_troca_a_confirmar() \
                        and rec._gz_termos_para_assinar_agora():
                    rec._gz_funil_marcar("t5")
        return super()._gz_programar_aviso_titular()

    @api.depends("funil_marcas")
    def _compute_funil_etapa(self):
        for rec in self:
            marcas = [c for c in (rec.funil_marcas or {}) if c in ORDEM_FUNIL] \
                if isinstance(rec.funil_marcas, dict) else []
            rec.funil_etapa = max(marcas, key=ORDEM_FUNIL.get) if marcas else False

    @api.depends("company_id", "website_id")
    def _compute_gz_pedir_selfie(self):
        for rec in self:
            rec.gz_pedir_selfie = rec._gz_pedir_selfie()

    def _gz_pedir_selfie(self):
        """A chave "Pedir selfie" da unidade DO PEDIDO (padrão desligada)."""
        self.ensure_one()
        return bool(self.sudo()._gz_empresa().gz_adesao_pedir_selfie)

    # ── Medição do funil ────────────────────────────────────────────────
    def _gz_funil_marcar(self, etapa, quando=None):
        """Grava a PRIMEIRA vez que o pedido chegou à `etapa` (UTC). Nenhum dado pessoal: só a
        etapa e o horário. Nunca derruba o fluxo."""
        if etapa not in ORDEM_FUNIL:
            return False
        momento = fields.Datetime.to_string(quando or fields.Datetime.now())
        for rec in self.sudo():
            marcas = dict(rec.funil_marcas) if isinstance(rec.funil_marcas, dict) else {}
            if etapa in marcas:
                continue
            marcas[etapa] = momento
            rec.write({"funil_marcas": marcas})
        return True

    # ── A sessão da assinatura (condição jurídica 1) ───────────────────
    @staticmethod
    def _gz_aparelho(user_agent):
        return hashlib.sha256((user_agent or "").encode()).hexdigest()[:32]

    def _gz_autenticar_navegador(self, user_agent=""):
        """O código acabou de ser confirmado NESTE navegador: devolve o segredo que fica só na
        sessão dele; o pedido guarda a hora, a impressão (pedido + segredo + aparelho) e o final do
        celular que recebeu o código."""
        self.ensure_one()
        registro = self.sudo()
        segredo = secrets.token_urlsafe(24)
        metodo = registro._gz_metodo_autenticacao()
        registro.write({
            "autenticado_em": fields.Datetime.now(),
            "autenticacao_hash": registro._gz_hash("aut:%s:%s" % (
                segredo, self._gz_aparelho(user_agent))),
            "autenticacao_final": so_digitos(registro._gz_celular_do_pedido())[-4:] or False,
            # FW2: por quais canais o código confirmado chegou (a evidência da assinatura)
            "autenticacao_metodo": metodo,
            "autenticacao_email": gz_mascarar_email(registro.email_codigo)
            if "email" in metodo else False,
            "autenticacao_canais": registro.codigo_canais or False,
        })
        registro._gz_funil_marcar("codigo")
        return segredo

    def _gz_autenticacao_valida(self, segredo, user_agent=""):
        """O segredo da sessão vale para ESTE pedido, neste aparelho e dentro da janela?"""
        self.ensure_one()
        registro = self.sudo()
        if not segredo or not isinstance(segredo, str) or len(segredo) > 100 \
                or not registro.autenticado_em or not registro.autenticacao_hash:
            return False
        agora = fields.Datetime.now()
        if agora - registro.autenticado_em > timedelta(minutes=JANELA_AUTENTICACAO_MIN) \
                or registro.autenticado_em > agora + timedelta(seconds=5):
            return False
        return hmac.compare_digest(registro.autenticacao_hash, registro._gz_hash(
            "aut:%s:%s" % (segredo, self._gz_aparelho(user_agent))))

    def _gz_evidencia_da_sessao(self, segredo, ip, user_agent):
        """A evidência do contrato com o `gz_sign` (FM1): método, destino mascarado, quando, IP,
        aparelho, referência da sessão (hash, nunca o segredo) e o pedido como origem."""
        self.ensure_one()
        registro = self.sudo()
        metodo = registro.autenticacao_metodo or "codigo_whatsapp"
        return {
            "metodo": metodo,
            "destino_mascarado": "****%s" % (registro.autenticacao_final or "")
            if "whatsapp" in metodo else "",
            # FW2: o e-mail que recebeu o código (mascarado) e o resultado de cada canal
            "email_mascarado": registro.autenticacao_email or "",
            "canais": registro.autenticacao_canais or "",
            "autenticado_em": registro.autenticado_em,
            "ip": (ip or "")[:64],
            "user_agent": (user_agent or "")[:255],
            "sessao_ref": hashlib.sha256(("sessao:%s:%s" % (registro.id, segredo)).encode())
            .hexdigest()[:64],
            "origem": registro,
        }

    @api.private
    def _gz_sign_identidade_autenticada(self):
        """O gancho do `gz_sign` (FM1): quem confirmou o código neste pedido — o CPF do pedido e o
        celular do pedido (o que recebeu o código)."""
        self.ensure_one()
        registro = self.sudo()
        return {"cpf": registro.cpf or "", "celular": registro._gz_celular_do_pedido() or "",
                # FW2: o e-mail que recebeu o código (quando o código chegou só por ele, é a prova)
                "email": registro.email_codigo or ""}

    # ── Revisar e assinar (T5) ─────────────────────────────────────────
    def _gz_termos_para_assinar_agora(self):
        """Os termos deste pedido abertos para assinar agora (o principal e o complementar)."""
        self.ensure_one()
        return self.sudo()._gz_termos().filtered(
            lambda c: c.estado != "assinado" and c.request_id and c.request_id.state == "enviado"
        ).sorted("id")

    def _gz_signatario_do_titular(self, contrato):
        """O signatário do titular no termo (não o "só cópia"), ainda sem assinar."""
        self.ensure_one()
        registro = self.sudo()
        signatarios = contrato.sudo().request_id.signatario_ids.filtered(
            lambda s: s.funcao != "copia" and s.state not in ("assinado", "recusado"))
        return signatarios.filtered(lambda s: s.partner_id == registro.titular_id)[:1] \
            or signatarios[:1]

    def _gz_plano_do_pedido(self):
        """O plano comercial que vale para este pedido: o do vínculo do titular (congelado na
        adesão) ou, sem ele, o vigente do convênio."""
        self.ensure_one()
        registro = self.sudo()
        plano = registro.titular_vinculo_id.plano_id \
            if "plano_id" in registro.titular_vinculo_id._fields else False
        if plano:
            return plano
        convenio = registro.titular_vinculo_id.convenio_id or registro.convenio_id
        return self.env["gz.clinica.plano.comercial"].sudo().gz_vigente(convenio)

    def _gz_linhas_do_resumo(self):
        """As 3 linhas da tela de assinar: quanto paga, a permanência e se sair."""
        self.ensure_one()
        registro = self.sudo()
        convenio = (registro.titular_vinculo_id.convenio_id or registro.convenio_id).sudo()
        linhas = registro.dependente_ids.filtered(
            lambda l: l.situacao in ("novo", "aguardando", "conferencia"))
        quantos = len(linhas)
        valor_dep = convenio.valor_dependente or 0.0
        if registro.tipo == "cadastro":
            total = (convenio.valor_mensalidade or 0.0) + quantos * valor_dep
            if quantos:
                pagar = self.env._("Você paga %(t)s por mês na conta de luz (titular e %(n)s "
                                   "dependente(s)).", t=formatar_reais(total) or "R$ 0", n=quantos)
            else:
                pagar = self.env._("Você paga %s por mês na conta de luz.",
                                   formatar_reais(total) or "R$ 0")
        else:
            pagar = self.env._("A sua mensalidade aumenta %(t)s por mês na conta de luz (%(n)s "
                               "dependente(s)).", t=formatar_reais(quantos * valor_dep) or "R$ 0",
                               n=quantos)
        plano = registro._gz_plano_do_pedido()
        meses = plano.permanencia_meses if plano else 0
        if meses:
            permanencia = self.env._("Permanência mínima de %s meses.", meses)
        else:
            permanencia = self.env._("Sem permanência mínima.")
        modelo = plano.multa_modelo if plano else "nenhuma"
        if not meses or modelo == "nenhuma":
            sair = self.env._("Se quiser sair, é só avisar a recepção: sem multa.")
        elif modelo == "fixa":
            sair = self.env._("Se sair antes de %(m)s meses, há multa de %(v)s.", m=meses,
                              v=formatar_reais(plano.multa_valor_fixo) or "R$ 0")
        else:
            sair = self.env._("Se sair antes de %s meses, há multa proporcional aos meses que "
                              "faltam.", meses)
        return [pagar, permanencia, sair]

    def _gz_resumo_para_assinar(self, sessao_valida=False):
        """A tela "Revise e assine" (T5): {"nome", "cpf" (mascarado), "linhas", "termo",
        "contrato" (o endereço do PDF completo), "assinar" (há termo a assinar), "sessao" (a
        confirmação da página ainda vale: assina sem outro código), "final" (do celular do código
        de agora), "dependentes" (primeiros nomes)} — ou {"assinar": False} sem termo."""
        self.ensure_one()
        registro = self.sudo()
        termos = registro._gz_termos_para_assinar_agora()
        if not termos:
            return {"assinar": False}
        signatario = registro._gz_signatario_do_titular(termos[-1])
        nome = signatario.nome or registro.t_nome or registro.titular_id.name or ""
        return {
            "assinar": True,
            "nome": nome,
            "cpf": mascarar_cpf(signatario.documento or registro.cpf),
            "linhas": registro._gz_linhas_do_resumo(),
            "termo": ", ".join(termos.mapped("display_name")),
            "contrato": "/adesao/termo",
            "sessao": bool(sessao_valida),
            "final": so_digitos(registro._gz_celular_do_pedido())[-4:],
            "dependentes": registro._gz_tela_primeiros(("novo", "aguardando", "conferencia")),
            "cadastro": registro.tipo == "cadastro",
            "convenio": (registro.titular_vinculo_id.convenio_id or registro.convenio_id)
            ._gz_adesao_nome_publico() if (registro.titular_vinculo_id.convenio_id
                                           or registro.convenio_id) else "",
        }

    def _gz_termo_pdf_para_ler(self):
        """(conteúdo base64, nome) do termo a assinar agora (o mais novo), ou (False, False)."""
        self.ensure_one()
        termo = self._gz_termos_para_assinar_agora()[-1:]
        pedido = termo.sudo().request_id
        if not pedido or not pedido.documento:
            return False, False
        return pedido.documento, pedido.documento_nome or "termo.pdf"

    def _gz_assinar_com_sessao(self, segredo, ip, user_agent):
        """Assina os termos abertos deste pedido com a confirmação da página (sem outro código),
        pela API do `gz_sign`. Recusa (UserError) se a sessão não vale; o `gz_sign` confere tudo
        de novo. Assinado, a cópia vai pelo WhatsApp (`termo_copia`). Devolve os termos
        assinados."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()        # FN5: a linha do pedido antes de tudo
        if registro.estado not in ESTADOS_ABERTOS:
            raise UserError(self.env._("Este pedido não está esperando assinatura."))
        if not registro._gz_autenticacao_valida(segredo, user_agent):
            raise UserError(self.env._("Confirme o código para assinar."))
        termos = registro._gz_termos_para_assinar_agora()
        if not termos:
            raise UserError(self.env._("Não há termo esperando a sua assinatura."))
        evidencia = registro._gz_evidencia_da_sessao(segredo, ip, user_agent)
        assinados = termos.browse()
        for contrato in termos:
            pedido = contrato.sudo().request_id
            signatario = registro._gz_signatario_do_titular(contrato)
            if not signatario:
                continue
            if pedido._gz_assinar_por_autenticacao_previa(signatario, evidencia):
                assinados |= contrato
        if assinados:
            registro.write({"aceite_em": fields.Datetime.now()})   # o "Li e concordo" da T5
        for contrato in assinados:
            registro._gz_avisar("termo_copia", chave="termo_copia:%s" % contrato.id,
                                contexto={"contrato_id": contrato.id}, imediato=True)
        return assinados

    def _gz_link_termo_assinado(self, contrato_id=None):
        """O link do PDF assinado para a mensagem `termo_copia` (gerado NO ENVIO): o documento
        final pelo link do signatário do titular no `gz_sign` (`/gz/sign/<token>/documento`, que
        serve o PDF a quem assinou)."""
        self.ensure_one()
        registro = self.sudo()
        contrato = self.env["gz.contrato"].sudo().browse(contrato_id or []).exists() \
            or registro._gz_termos().filtered(lambda c: c.estado == "assinado").sorted("id")[-1:]
        pedido = contrato.request_id
        if not pedido or pedido.state != "assinado":
            return ""
        signatario = pedido.signatario_ids.filtered(
            lambda s: s.partner_id == registro.titular_id and s.state == "assinado")[:1] \
            or pedido.signatario_ids.filtered(lambda s: s.state == "assinado")[:1]
        if not signatario:
            return ""
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/gz/sign/%s/documento" % (base, signatario._gz_gerar_token())

    # ── As fotos depois da assinatura (T6) ─────────────────────────────
    def _gz_fotos_da_tela(self):
        """A tela das fotos: {"faltam": [campos], "salvas": {campo: bool}, "tipo_documento",
        "selfie" (a chave da unidade), "escolha", "aviso" (o alerta), "titulo", "recepcao"} — ou
        {"faltam": []} quando não há nada a pedir (inclusão, pedido encerrado)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "cadastro" or registro.estado not in ESTADOS_ABERTOS:
            return {"faltam": []}
        recepcao = registro._gz_empresa()._gz_adesao_recepcao()
        exigidas = registro._gz_fotos_exigidas()
        if "foto_documento_verso" not in exigidas:
            exigidas.append("foto_documento_verso")        # aparece se a pessoa escolher RG
        return {
            "faltam": registro._gz_fotos_faltando(),
            "campos": [campo for campo, _rotulo in registro.FOTOS if campo in exigidas],
            "salvas": {campo: bool(registro[campo]) for campo, _rotulo in registro.FOTOS},
            "tipo_documento": registro.tipo_documento or "",
            "selfie": registro._gz_pedir_selfie(),
            "escolha": registro.docs_escolha or "",
            # FN1 (2110b): o aviso vira o ALERTA da tela (a mesma frase da tela final)
            "aviso": registro._gz_docs_alerta(),
            "titulo": registro._gz_fotos_titulo(),
            "recepcao": {chave: recepcao[chave] for chave in ("nome", "numero", "wa_link",
                                                               "horario")},
            "numero": registro.name or "",
            # a cópia do PDF pelo WhatsApp (momento `termo_copia`) está ligada nesta unidade? No
            # modo restrito do WhatsApp (FW1) ela não sai: a tela fala do e-mail (`copia_email`).
            "copia": registro._gz_empresa()._gz_adesao_mensagem("termo_copia")["ativo"]
            and not modo_restrito(self.env),
            "copia_email": modo_restrito(self.env)
            and bool(registro.t_email or registro.titular_id.email),
        }

    def _gz_fotos_receber(self, dados, concluir=False):
        """Grava as fotos que chegaram pela tela das fotos ({campo: base64, "tipo_documento"}).
        Cada foto é salva na hora (quem para no meio não tira de novo), sem aviso à equipe; o aviso
        sai uma vez — no "Enviar agora" (`concluir`) ou quando não falta mais nada. Devolve o que
        ainda falta."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()        # FN5: a linha do pedido antes de tudo
        if registro.tipo != "cadastro" or registro.estado not in ESTADOS_ABERTOS:
            raise UserError(self.env._("Este pedido não está recebendo documentos por aqui."))
        dados = dados if isinstance(dados, dict) else {}
        aceitos = registro._gz_fotos_exigidas() + ["foto_documento_verso"]
        valores = {}
        tipo = registro._gz_tipo_documento_valido(dados.get("tipo_documento"))
        if tipo:
            valores["tipo_documento"] = tipo
        recebidos = []
        for campo, rotulo in registro.FOTOS:
            if campo in aceitos and dados.get(campo):
                valores.update(registro._gz_valores_arquivo(campo, dados[campo],
                                                            self.env._(rotulo)))
                recebidos.append(self.env._(rotulo))
        if valores:
            registro.write(valores)
        faltam = registro._gz_fotos_faltando()
        pedidos = [c for c in registro._gz_docs_pedidos_lista() if c not in faltam
                   and not registro[c]]
        pendente = bool(faltam or pedidos)
        if registro.documentos_pendentes != pendente:
            registro.write({"documentos_pendentes": pendente})
        if not pendente:
            registro.write({"docs_pedidos": False, "docs_tokens": False, "docs_hash": False,
                            "docs_expira": False})
            registro._gz_funil_marcar("documentos")
        if (concluir or not pendente) and (recebidos or concluir):
            registro._gz_fotos_avisar(faltam)
        if concluir:
            registro._gz_docs_escolher("agora")
        return faltam

    def _gz_fotos_avisar(self, faltam):
        """O aviso à equipe das fotos que chegaram pela tela (o mesmo do link de documentos)."""
        self.ensure_one()
        registro = self.sudo()
        rotulos = dict(registro.FOTOS)
        chegaram = [self.env._(rotulos[c]) for c, _r in registro.FOTOS
                    if registro[c] and c in registro._gz_fotos_exigidas()]
        if not chegaram:
            return False
        registro._gz_alertar(self.env._("Documentos recebidos pela página, depois da assinatura: "
                                        "%s — conferir.", ", ".join(chegaram)))
        registro._gz_avisar_documentos_recebidos(", ".join(chegaram),
                                                 [self.env._(rotulos[c]) for c in faltam])
        return True

    def _gz_docs_escolher(self, escolha):
        """A escolha da tela das fotos. "Levo na recepção" avisa a equipe (alerta e nota: use
        "Capturar" no balcão) e para os lembretes de documentos."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()        # FN5: a linha do pedido antes de tudo
        if escolha not in dict(ESCOLHAS_DOCUMENTOS):
            raise UserError(self.env._("Escolha não reconhecida."))
        if registro.tipo != "cadastro" or registro.estado not in ESTADOS_ABERTOS:
            raise UserError(self.env._("Este pedido não está recebendo documentos por aqui."))
        if registro.docs_escolha == escolha:
            return True
        registro.write({"docs_escolha": escolha, "docs_escolha_em": fields.Datetime.now()})
        if escolha == "depois":
            return registro._gz_docs_link_agora()
        if escolha == "recepcao":
            texto = self.env._("Vai levar os documentos na recepção: quando a pessoa chegar, use "
                               "\"Capturar\" em cada documento.")
            registro._gz_alertar(texto)
            registro.message_post(body=texto, message_type="notification",
                                  subtype_xmlid="mail.mt_note",
                                  author_id=self.env.ref("base.partner_root").id)
        return True


    def _gz_docs_link_agora(self):
        """"Enviar depois" (prévia funcional da FM2): o link de documentos vai NA HORA pelo WhatsApp
        (momento `documentos_faltam`, fora da janela; os lembretes seguem depois, contados a partir
        deste envio). Devolve a frase da tela ("…vale até dd/mm"), ou "" quando a mensagem não sai
        (momento desligado na unidade, sem celular)."""
        self.ensure_one()
        registro = self.sudo()
        faltam = registro._gz_fotos_faltando()
        if not faltam or not registro._gz_destino_whatsapp() \
                or not registro._gz_empresa()._gz_adesao_mensagem("documentos_faltam")["ativo"]:
            return ""
        if modo_restrito(self.env):
            # FW1: "Enviar depois" pela página é envio automático — no modo restrito do WhatsApp
            # o link não sai (fica registrado como não enviado, e a recepção reenvia se precisar).
            registro._gz_avisar("documentos_faltam", chave=CHAVE_DOCUMENTOS_DEPOIS,
                                contexto={"pedidos": faltam}, imediato=True)
            return ""
        registro._gz_avisar("documentos_faltam", chave=CHAVE_DOCUMENTOS_DEPOIS,
                            contexto={"pedidos": faltam}, imediato=True)
        # FN4: o link diz o que falta — o "em aprovação" que esperava a tela das fotos não sai
        # junto (`envio._gz_por_que_nao_vale`): uma mensagem só.
        registro._gz_fila_reconferir()
        vale = registro._gz_hora_local(registro._gz_docs_vence(), "%d/%m")
        return self.env._("Enviamos agora no seu WhatsApp o link para as fotos — vale até %s.", vale)

    def _gz_docs_alerta(self):
        """O ALERTA dos documentos (FN1, 2110b; texto do dono): a liberação para agendar depende
        deles, e os três caminhos — agora, pelo link do WhatsApp ou na recepção DESTA unidade. A
        tela das fotos e o "Ainda falta" da tela final (depois de "Enviar depois" e "Levo na
        recepção") usam esta frase; sem prazo."""
        self.ensure_one()
        recepcao = self.sudo()._gz_empresa()._gz_adesao_recepcao()
        return self.env._(
            "Atenção: a liberação do seu cadastro para agendar consultas e exames depende do "
            "recebimento destes documentos. Envie agora, depois pelo link que chega no seu "
            "WhatsApp, ou leve à recepção da %s.", recepcao["nome"])

    def _gz_docs_frase_recepcao(self, campos=None):
        """FN4 (2110b; frase do dono): o {faltam_frase} de quem escolheu "Levo na recepção" — "Leve
        a conta de luz e o documento com foto à recepção da <unidade>. A liberação do seu cadastro
        para agendar consultas e exames depende desses documentos." Só o que ainda falta
        (`campos`, padrão: as fotos que faltam); sem prazo. "" sem nada a levar."""
        self.ensure_one()
        registro = self.sudo()
        campos = registro._gz_fotos_faltando() if campos is None else campos
        itens = []
        for campo in campos:
            item = LEVAR_NA_RECEPCAO.get(campo)
            if item and self.env._(item) not in itens:
                itens.append(self.env._(item))
        if not itens:
            return ""
        unidade = registro._gz_empresa()._gz_adesao_recepcao()["nome"]
        if len(itens) > 1:
            return self.env._(
                "Leve %(d)s à recepção da %(u)s. A liberação do seu cadastro para agendar "
                "consultas e exames depende desses documentos.", d=_juntar(itens), u=unidade)
        return self.env._(
            "Leve %(d)s à recepção da %(u)s. A liberação do seu cadastro para agendar consultas e "
            "exames depende desse documento.", d=itens[0], u=unidade)

    def _gz_fotos_quantas(self):
        """Quantas fotos faltam, como a pessoa conta: a conta de luz, o documento (o verso do RG
        é a mesma foto do documento para ela) e a selfie onde a unidade pede; 0 sem nada."""
        self.ensure_one()
        faltam = self.sudo()._gz_fotos_faltando()
        if not faltam:
            return 0
        return len([c for c in faltam if c != "foto_documento_verso"]) or 1

    def _gz_fotos_titulo(self):
        """O título da tela das fotos (FN1): "Faltam só 2 fotos", "Falta só 1 foto"."""
        self.ensure_one()
        quantas = self._gz_fotos_quantas()
        if quantas == 1:
            return self.env._("Falta só 1 foto")
        if quantas:
            return self.env._("Faltam só %s fotos", quantas)
        return self.env._("Fotos dos documentos")

    def _gz_conferencia_espera_fotos(self):
        """A frase do prazo enquanto o cadastro não tem os documentos: a conferência não começa sem
        eles, então a tela não promete horário ("assim que recebermos as 2 fotos")."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "cadastro":
            return ""
        fotos = registro._gz_fotos_quantas()
        if not fotos:
            return ""
        if fotos == 1:
            return self.env._("assim que recebermos a foto que falta")
        return self.env._("assim que recebermos as %s fotos", fotos)


class GzClinicaAdesaoFunilTela(models.Model):
    """Quantos pedidos chegaram a cada etapa do funil curto (FM2): uma linha por pedido e etapa
    alcançada, com o horário e os minutos desde a entrada. Sem dado pessoal."""
    _name = "gz.clinica.adesao.funil.tela"
    _description = "Funil do autoatendimento por etapa"
    _auto = False
    _order = "em desc"

    adesao_id = fields.Many2one("gz.clinica.adesao", "Pedido", readonly=True)
    etapa = fields.Selection(ETAPAS_FUNIL, "Etapa", readonly=True)
    em = fields.Datetime("Chegou em", readonly=True)
    company_id = fields.Many2one("res.company", "Unidade", readonly=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True)
    tipo = fields.Selection([("inclusao", "Inclusão de dependentes"),
                             ("cadastro", "Cadastro novo de titular")], "Tipo", readonly=True)
    minutos = fields.Float("Minutos desde a entrada", readonly=True, aggregator="avg")
    quantidade = fields.Integer("Pedidos", readonly=True, aggregator="sum")

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        etapas = ", ".join("(%d, '%s')" % (ORDEM_FUNIL[chave], chave) for chave, _r in ETAPAS_FUNIL)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %(t)s AS (
                SELECT a.id * 100 + k.ordem AS id, a.id AS adesao_id, k.etapa AS etapa,
                       (a.funil_marcas ->> k.etapa)::timestamp AS em,
                       a.company_id, a.convenio_id, a.tipo,
                       GREATEST(EXTRACT(EPOCH FROM ((a.funil_marcas ->> k.etapa)::timestamp
                           - COALESCE((a.funil_marcas ->> 't1')::timestamp, a.create_date)))
                           / 60.0, 0) AS minutos,
                       1 AS quantidade
                  FROM gz_clinica_adesao a
                  CROSS JOIN (VALUES %(e)s) AS k(ordem, etapa)
                 WHERE a.funil_marcas IS NOT NULL AND (a.funil_marcas ? k.etapa)
            )""" % {"t": self._table, "e": etapas})

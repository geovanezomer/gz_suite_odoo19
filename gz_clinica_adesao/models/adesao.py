# -*- coding: utf-8 -*-
"""Autoatendimento: o associado inclui dependentes pela página do site.

Fluxo da fase 1 (quem JÁ é associado):
  CPF → código pelo WhatsApp no celular DO CADASTRO → dados dos
  dependentes → aceite → inclusão (o mesmo caminho do portal e da
  recepção, com as regras do plano) → termo de inclusão para assinar.

Sem login: o código no celular que já está no cadastro prova que quem
preenche é o dono dele — o mesmo nível de confiança do login no portal.
Ninguém inclui dependente no nome de outro só por saber o CPF.

A inclusão vale na hora e o termo formaliza — a MESMA regra da recepção
e do portal. (Na fase 2, adesão de quem ainda não é associado, nada
entra no cadastro antes da assinatura.)

Núcleo do pedido no upgrade do autoatendimento (AD2A, onda a2, 15/10/2026; decisao_admin §2.9,
§3, §4.4):
* o código sai pelo texto do momento `codigo` da unidade, na hora e com a finalidade "processo"
  (o opt-out de divulgação não barra o que a pessoa pediu na tela, D4); a situação do provedor
  vira uma frase na tela; `celular_final` guarda os 4 dígitos que a página mostra;
* os avisos à equipe falam "Pré-cadastro" ou "Pedido de inclusão" e o WhatsApp a ela vai pela
  FILA (`resp_conferir`, `resp_atrasada`), nunca dentro da requisição; o "parou no meio" também
  (`retomada_*`), e `_cron_avisos` só converte sobras do legado para a fila;
* o pedido parado só é encerrado depois do que o lembrete prometeu (F1); os carimbos estáveis do
  funil (`primeiro_envio_em`, `assinada_em`, F6); as fotos de pedido encerrado há mais de 180
  dias saem (A9); horas sempre na hora local da unidade (`_gz_hora_local`, A19).

Entrega 1710c (FC5): a inclusão com troca de celular não gera termo até a troca ser confirmada
(C1-1); o código no celular DO CADASTRO (página ou convite) passa por cima do pedido aberto do
mesmo CPF feito com outro celular (C1-4); o convite não abre o formulário quando o CPF já tem
pedido aberto de outro titular (N4); a "possível duplicidade" diz "no pedido"/"no cadastro" e não
cita pedido nem pessoa de outra unidade (N7, C1-2).
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

# Fonte única (integração da onda c1): "número sem WhatsApp" e telefone fixo são do Whats MKT.
from odoo.addons.gz_clinica.models.paciente_filiacao import (
    filiacao_limpa, filiacao_problema, filiacao_tipo_problema, tem_controle)
from odoo.addons.whatsapp_mkt.models.wl_conexao import numero_sem_whatsapp, telefone_fixo  # noqa: F401
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

CODIGO_VALIDADE_MIN = 10
CODIGO_TENTATIVAS = 5
CODIGO_ENVIOS = 3
TERMO_FORA = ("cancelado", "recusado", "nao_aplica")
#: o "parou no meio" de cada tipo de pedido (momentos de captação da fila)
RETOMADAS = ("retomada_inclusao", "retomada_cadastro")
#: pedido encerrado: depois disto, as fotos saem (LGPD, A9); sem ninguém incluído, sai tudo
LIMPEZA_DIAS = 180
#: A relação com o titular é PERGUNTADA, nunca restrita (dono, 02/11/2026): se o titular aceita o
#: dependente, qualquer vínculo serve — nenhuma regra de preço, idade ou limite lê este campo.
#: 2611b: enteado e avô/avó; "Outro" virou "Outro vínculo" (os valores gravados não mudam).
PARENTESCO = [
    ("filho", "Filho(a)"), ("enteado", "Enteado(a)"), ("conjuge", "Cônjuge ou companheiro(a)"),
    ("pai_mae", "Pai ou mãe"), ("neto", "Neto(a)"), ("avo", "Avô ou avó"),
    ("irmao", "Irmão(ã)"), ("outro", "Outro vínculo"),
]


def so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def celular_do_cadastro(numero):
    """O número do cadastro serve para mandar código pelo WhatsApp? Vazio ou fixo: não (A6). Fixo
    e "número sem WhatsApp" são regras do Whats MKT (`wl_conexao.telefone_fixo` e
    `numero_sem_whatsapp`, a fonte única desde a integração da onda c1): aqui só se chama."""
    return bool(so_digitos(numero)) and not telefone_fixo(numero)


#: FP1/F7: o CPF do dependente é obrigatório no site a partir desta idade (anos completos)
IDADE_CPF_OBRIGATORIO = 18


def idade_em(nascimento, hoje):
    """Anos completos de quem nasceu em `nascimento`, na data `hoje` (29/02 faz aniversário em
    01/03 nos anos comuns)."""
    return hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))


def cpf_valido(cpf):
    """Dígitos verificadores do CPF (módulo 11)."""
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(d[tamanho]):
            return False
    return True


class GzClinicaAdesao(models.Model):
    _name = "gz.clinica.adesao"
    _description = "Solicitação de autoatendimento"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    # FE3c (19/10/2026): a atividade agendada DENTRO da requisição do associado (site, link
    # pessoal, assinatura pelo link, webhook do WhatsApp) — "Conferir…", "… para aprovar", "Termo
    # recusado/vencido", "Termo não gerado", "Ligar: WhatsApp não entregue", "Pediu para sair do
    # WhatsApp" — nascia com `create_uid` = usuário público (o fluxo roda em `sudo`, mas com o uid
    # dele). Ao abrir o pedido, o `/mail/data` lê o contato de quem criou a atividade SEM `sudo`
    # (`mail/models/mail_activity.py:663`) e a regra de `res.users` recusa a secretária: diálogo
    # "Access Error" e o chatter sem atividades. Ponto único: agendada pelo servidor (`sudo`) com um
    # usuário que não é interno, a atividade nasce como o OdooBot. Pelo RPC nada muda (o `call_kw`
    # nunca roda em `sudo`); usuário interno continua aparecendo como quem criou.
    def activity_schedule(self, act_type_xmlid="", date_deadline=None, summary="", note="",
                          **act_values):
        if self.env.su and not self.env.user._is_internal():
            return super(GzClinicaAdesao, self.with_user(SUPERUSER_ID)).activity_schedule(
                act_type_xmlid, date_deadline, summary, note, **act_values)
        return super().activity_schedule(act_type_xmlid, date_deadline, summary, note,
                                         **act_values)

    name = fields.Char("Solicitação", default="Nova", copy=False, readonly=True)
    tipo = fields.Selection([("dependente", "Inclusão de dependentes")],
                            default="dependente", required=True, readonly=True)
    estado = fields.Selection([
        ("identificando", "Aguardando o código"),
        ("identificada", "Preenchendo"),
        ("aguardando_assinatura", "Aguardando assinatura"),
        ("pendente", "Pendente de conferência"),
        ("concluida", "Concluída"),
        ("cancelada", "Cancelada"),
    ], default="identificando", required=True, tracking=True, index=True)
    titular_id = fields.Many2one("res.partner", "Titular", readonly=True, index=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True, index=True,
                                  help="O convênio escolhido na página (pela cidade).")
    titular_vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Convênio do titular",
                                         readonly=True)
    # A empresa é a UNIDADE que atende o convênio ("Filial que atende"):
    # é a recepção dela que confere e recebe o contato. Sem filial, a do site.
    company_id = fields.Many2one("res.company", "Empresa", readonly=True, index=True)
    cpf = fields.Char("CPF informado", readonly=True, index=True)
    celular_final = fields.Char("Código enviado para", readonly=True,
                                help="Só os 4 últimos dígitos do número, como a página mostrou.")
    codigo_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    codigo_expira = fields.Datetime(readonly=True, copy=False)
    codigo_tentativas = fields.Integer(readonly=True, copy=False)
    codigo_envios = fields.Integer(readonly=True, copy=False)
    acesso_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    identificada_em = fields.Datetime(readonly=True)
    # "Na conferência desde" (decisao_admin §2.4): o uso não muda — o carimbo estável do 1º
    # envio é `primeiro_envio_em`, e o da entrada na aprovação, `assinada_em`.
    enviada_em = fields.Datetime("Na conferência desde", readonly=True)
    concluida_em = fields.Datetime(readonly=True)
    # Fundação a0 (15/10/2026): carimbos estáveis do funil (F6); quem grava é a AD2A.
    primeiro_envio_em = fields.Datetime(
        "Enviado pela primeira vez em", readonly=True, index=True,
        help="Quando o pedido foi enviado pela primeira vez. Não muda com alteração nem assinatura.")
    assinada_em = fields.Datetime(
        "Termos assinados em", readonly=True,
        help="Quando o último termo que faltava foi assinado (entrada na aprovação).")
    aceite_em = fields.Datetime("Aceite do termo em", readonly=True)
    ip = fields.Char("IP", readonly=True)
    pagina = fields.Char("Página de origem", readonly=True)
    website_id = fields.Many2one("website", readonly=True)
    dependente_ids = fields.One2many("gz.clinica.adesao.dependente", "adesao_id", "Dependentes")
    vinculo_ids = fields.Many2many("gz.clinica.paciente.convenio", string="Vínculos criados",
                                   readonly=True)
    contrato_id = fields.Many2one("gz.contrato", "Termo", readonly=True)
    contrato_estado = fields.Selection(related="contrato_id.estado", string="Situação do termo")
    motivo_pendencia = fields.Text("O que conferir", readonly=True)
    # ── Prazo da conferência ──
    prazo_em = fields.Datetime("Conferir até", readonly=True, index=True,
                               help="Passado este horário, o sistema avisa de novo.")
    atrasada = fields.Boolean("Atrasada", readonly=True, index=True)
    escalada_em = fields.Datetime("Aviso de atraso em", readonly=True)
    parado_ha = fields.Char("Parado há", compute="_compute_parado_ha")
    convite_id = fields.Many2one("gz.clinica.adesao.convite", "Aberta pelo convite", readonly=True)
    lembrete_em = fields.Datetime(
        "Lembrete de retomada em", readonly=True,
        help="Quando o lembrete de \"parou no meio\" foi registrado na fila (um por pedido). A "
             "situação da mensagem fica na aba Mensagens.")
    aviso_whatsapp = fields.Text(
        readonly=True, copy=False,
        help="OBSOLETO desde 19.0.5.8.0: o aviso à equipe vai pela fila de mensagens. O que "
             "sobrar aqui a rotina converte em mensagem da fila e apaga.")
    # Vários termos por pedido (10/10/2026): o pedido alterado depois da
    # assinatura ganha um termo complementar, e a aprovação exige todos.
    termo_ids = fields.Many2many("gz.contrato", "gz_clinica_adesao_termo_rel", "adesao_id",
                                 "contrato_id", string="Termos do pedido", readonly=True)

    def _gz_termos(self):
        """Os termos que valem para este pedido (o principal e os
        complementares), sem os cancelados, recusados ou dispensados."""
        self.ensure_one()
        return (self.sudo().termo_ids | self.sudo().contrato_id).filtered(
            lambda c: c.estado not in TERMO_FORA)

    def _compute_parado_ha(self):
        agora = fields.Datetime.now()
        for rec in self:
            if rec.estado != "pendente" or not rec.enviada_em:
                rec.parado_ha = False
                continue
            minutos = int((agora - rec.enviada_em).total_seconds() // 60)
            rec.parado_ha = ("%d min" % minutos if minutos < 60 else
                             "%d h %02d min" % (minutos // 60, minutos % 60) if minutos < 1440 else
                             "%d dia(s)" % (minutos // 1440))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Nova") == "Nova":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                    "gz.clinica.adesao") or "Nova"
        return super().create(vals_list)

    # ── Código de confirmação ─────────────────────────────────────────
    def _gz_hash(self, valor):
        """HMAC com o segredo do banco: o código e o acesso nunca ficam
        gravados em claro."""
        segredo = self.env["ir.config_parameter"].sudo().get_param("database.secret", "")
        return hmac.new(segredo.encode(), ("%s:%s" % (self.id, valor)).encode(),
                        hashlib.sha256).hexdigest()

    def _gz_enviar_codigo(self, ip=None):
        """Gera e envia um código novo — FW2 (22/10/2026): pelo e-mail (primeiro, na hora) e pelo
        WhatsApp (espera curta e disjuntor), o MESMO código: o texto do momento `codigo` da
        unidade, com o rodapé do processo, NA HORA — a pessoa espera na tela; o código nunca entra
        na fila (decisao_admin §2.9). Nada é gravado se o código não saiu por nenhum dos dois.

        A linha do pedido é travada antes de tudo (duas abas, o duplo clique): o mesmo destino de
        novo em menos de 30 s, com o código ainda valendo, devolve o aviso do que acabou de sair,
        sem mandar outro. `ip`: a conexão de quem pediu (o teto por conexão). Devolve o resultado
        dos dois canais (`codigo_canais.py`)."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()
        registro.invalidate_recordset()
        # O celular CERTO (02/10/2026): o informado no cadastro novo, o NOVO
        # de quem trocou de número, ou o do cadastro.
        celular = registro._gz_celular_destino()
        if not celular:
            raise UserError(_("Não há celular para enviar o código."))
        if registro.codigo_hash and registro.codigo_expira \
                and registro.codigo_expira > fields.Datetime.now() \
                and registro.codigo_tentativas < CODIGO_TENTATIVAS:
            repetido = registro._gz_codigo_repetido(celular, registro._gz_email_destino_codigo())
            if repetido:
                return repetido
        if registro.codigo_envios >= CODIGO_ENVIOS:
            raise UserError(_("Limite de códigos atingido. Comece de novo ou "
                              "fale com a recepção."))
        codigo = "%06d" % secrets.randbelow(1000000)
        # De onde veio o número (M10): o DO CADASTRO (nada informado na página) tem a saída "Não
        # tenho mais esse número"; o digitado agora, outro número.
        origem = "digitado" if registro.celular_novo_pendente else \
            "pedido" if registro.celular else "cadastro"
        resultado = registro._gz_disparar_codigo(celular, registro._gz_mensagem_texto(
            "codigo", {"codigo": codigo, "minutos": CODIGO_VALIDADE_MIN}), origem=origem,
            codigo=codigo, minutos=CODIGO_VALIDADE_MIN, momento="codigo", ip=ip)
        registro.write({
            "codigo_hash": self._gz_hash(codigo),
            "codigo_expira": fields.Datetime.now() + timedelta(minutes=CODIGO_VALIDADE_MIN),
            "codigo_tentativas": 0,
            "codigo_envios": registro.codigo_envios + 1,
            # Os 4 dígitos que a página mostra (A14: gravava 2).
            "celular_final": so_digitos(celular)[-4:],
        })
        registro._gz_alertar_email()
        return resultado

    def _gz_conferir_codigo(self, codigo):
        """Devolve o token de acesso da página, ou levanta UserError."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_validar_codigo(codigo)
        return registro._gz_marcar_identificada()

    def _gz_validar_codigo(self, codigo):
        """Confere o código do pedido "Aguardando o código" (conta a tentativa) ou levanta
        UserError."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado != "identificando":
            raise UserError(_("Esta solicitação já foi confirmada."))
        if not registro.codigo_expira or registro.codigo_expira < fields.Datetime.now():
            raise UserError(_("O código expirou. Peça um novo."))
        if registro.codigo_tentativas >= CODIGO_TENTATIVAS:
            raise UserError(_("Tentativas esgotadas. Peça um novo código."))
        registro.codigo_tentativas += 1
        if not hmac.compare_digest(registro.codigo_hash or "",
                                   self._gz_hash(so_digitos(codigo))):
            restantes = CODIGO_TENTATIVAS - registro.codigo_tentativas
            raise UserError(_("Código incorreto. Restam %s tentativa(s).") % restantes)
        return True

    # ── O pedido novo pelo CPF (FP1, gancho H2 da Gestão de Contratos) ──
    @api.model
    def _gz_paciente_por_cpf(self, cpf):
        """O contato ATIVO com estes dígitos de CPF (o paciente primeiro), ou vazio — a mesma
        consulta que a página do CPF fazia no controller."""
        Partner = self.env["res.partner"].sudo()
        digitos = so_digitos(cpf)
        if len(digitos) != 11:
            return Partner.browse()
        Partner.flush_model(["vat", "active", "is_paciente"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE active = TRUE AND vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY is_paciente DESC, id LIMIT 1""", (digitos,))
        linha = self.env.cr.fetchone()
        return Partner.browse(linha[0]) if linha else Partner.browse()

    @api.model
    def _gz_paciente_arquivado_por_cpf(self, cpf):
        """O PACIENTE ARQUIVADO com estes dígitos de CPF (o CPF de paciente é único: `gz_clinica`,
        `_check_cpf_unico_paciente`), ou vazio. O4B: o ex-associado que volta pela recepção."""
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        digitos = so_digitos(cpf)
        if len(digitos) != 11:
            return Partner.browse()
        Partner.flush_model(["vat", "active", "is_paciente", "is_company"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE active = FALSE AND is_paciente = TRUE AND COALESCE(is_company, FALSE) = FALSE
               AND vat IS NOT NULL AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY id LIMIT 1""", (digitos,))
        linha = self.env.cr.fetchone()
        return Partner.browse(linha[0]) if linha else Partner.browse()

    @api.model
    def _gz_vinculo_titular_do_cpf(self, cpf, convenio):
        """O vínculo de TITULAR ativo do paciente com este CPF neste convênio (a UC é da
        cooperativa; a cidade não importa, FM2), ou vazio."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        digitos = so_digitos(cpf)
        if len(digitos) != 11 or not convenio:
            return Vinculo.browse()
        self.env["res.partner"].flush_model(["vat", "active", "is_paciente"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE is_paciente = TRUE AND active = TRUE AND vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s LIMIT 1""", (digitos,))
        linha = self.env.cr.fetchone()
        if not linha:
            return Vinculo.browse()
        return Vinculo.search([
            ("paciente_id", "=", linha[0]), ("tipo_titularidade", "=", "titular"),
            ("convenio_id", "=", convenio.id), ("ativo", "=", True)], limit=1)

    @api.model
    def _gz_pedido_novo(self, cpf, convenio, empresa, valores=None, identificada=False,
                        celular=None, autor=None, sem_celular=False):
        """O pedido que nasce de um CPF num convênio (FP1, gancho H2): a decisão "cadastro novo
        ou inclusão" que morava na rota `/adesao/api/identificar`, num ponto só, para a página e
        para quem preenche o contrato pela pessoa (a recepção).

        * titular ATIVO deste convênio → inclusão (`titular_id`, `titular_vinculo_id`); sem
          celular no cadastro, o alerta da troca (A6);
        * DEPENDENTE ativo de outra família → recusa (nada nasce);
        * CPF que já tem cadastro → cadastro novo com `cadastro_existente_id` (o `titular_id` só
          quando o celular do cadastro pode provar a identidade, A1) e o alerta do caso;
        * CPF sem cadastro → cadastro novo.

        `valores`: os campos da origem (ip, site, página). Padrão = a página: o pedido nasce em
        "Confirmando o código". `identificada` (com `celular`, 11 dígitos de celular): nasce já
        em "Preenchendo" com esse celular — o código é confirmado depois, no aparelho da pessoa,
        na assinatura. `autor` (res.users): a nota "Contrato preenchido pela recepção por X".
        `sem_celular` (FR9, só a recepção, com `identificada`): o termo vai ser impresso e assinado
        em papel — o pedido nasce com `assinatura_papel` e o celular pode faltar (nada é enviado à
        pessoa: `termo_papel.py`).
        Os limites por navegador e conexão continuam na rota (são da página).

        Devolve {"adesao", "erro", "encontrado", "final", "aviso"}; com `erro`, nada nasce."""
        Adesao = self.sudo()
        resultado = {"adesao": Adesao.browse(), "erro": False, "encontrado": False,
                     "final": "", "aviso": ""}
        cpf = so_digitos(cpf)
        if not cpf_valido(cpf):
            return dict(resultado, erro=_("CPF inválido. Confira os números."))
        base = dict(valores or {}, cpf=cpf, convenio_id=convenio.id, company_id=empresa.id)
        if identificada and sem_celular:
            base["assinatura_papel"] = True
        if identificada and sem_celular and not so_digitos(celular):
            base.update(estado="identificada", identificada_em=fields.Datetime.now(),
                        celular=False)
        elif identificada:
            numero = so_digitos(celular)[-11:]
            if len(numero) != 11 or not celular_do_cadastro(numero):
                return dict(resultado, erro=_("Informe o celular com WhatsApp da pessoa (DDD + "
                                              "número)."))
            base.update(estado="identificada", identificada_em=fields.Datetime.now(),
                        celular=numero)
        paciente = self._gz_paciente_por_cpf(cpf)
        if not paciente and identificada:
            # O4B (onda 4, "Voltar a ser associado"): na recepção, o ex-associado ARQUIVADO (quem
            # sai do convênio é arquivado, `gz_clinica/models/arquivamento.py`) é o MESMO cadastro:
            # sem isto, o pedido nascia como pessoa nova e a aprovação esbarrava no CPF único de
            # paciente (ou duplicava o prontuário). O site continua só com o cadastro ativo.
            paciente = self._gz_paciente_arquivado_por_cpf(cpf)
        vinculo = self._gz_vinculo_titular_do_cpf(cpf, convenio)
        aviso_celular = ""
        if identificada and base.get("celular"):
            # Obra 0811 (Q3; ENG-CONTATO §2.9): o celular digitado na recepção passa pela regra
            # única do núcleo, ANTES de nascer o pedido — de alguém da equipe, recusa; de outro
            # contato, o aviso vai para a conferência.
            pessoa = (vinculo.paciente_id if vinculo else paciente).sudo()
            try:
                aviso_celular = pessoa._gz_celular_conferir(base["celular"])
            except UserError as recusa:
                return dict(resultado, erro=str(recusa.args[0] if recusa.args else recusa))
        if vinculo:
            titular = vinculo.paciente_id
            adesao = Adesao.create(dict(base, tipo="inclusao", titular_id=titular.id,
                                        titular_vinculo_id=vinculo.id))
            resultado["adesao"] = adesao
            if aviso_celular:
                adesao._gz_alertar(aviso_celular)
            if celular_do_cadastro(titular.phone):
                resultado.update(encontrado=True, final=so_digitos(titular.phone)[-4:])
            else:
                # Titular ativo SEM celular (ou com telefone fixo) no cadastro (A6): o caminho da
                # inclusão, como no "Não tenho mais esse número" — o celular informado recebe o
                # código e o pedido chega marcado como troca de celular.
                adesao._gz_alertar(_("Titular sem celular no cadastro: o celular foi informado "
                                     "na página. Confirme a identidade e atualize o cadastro."))
                resultado["aviso"] = _(
                    "Encontramos o seu cadastro, mas ele está sem um celular com WhatsApp. "
                    "Informe o seu celular: a equipe confirma a troca de número na conferência "
                    "do pedido.")
            return self._gz_pedido_novo_autor(resultado, autor)
        # Dependente ativo de alguém, em qualquer convênio: a família pela primitiva única
        # (`gz_titular_familia_id`, T5 12/10/2026). Obra 0811 (BUG-11; O9 do dono: só o titular
        # assina a saída): a frase diz os 2 passos, e não manda a própria recepção "falar com a
        # recepção" (o Contrato novo do balcão também passa por aqui).
        if paciente and paciente.sudo().gz_titular_familia_id:
            return dict(resultado, erro=_(
                "Este CPF está cadastrado como DEPENDENTE de outro titular. Para ter um contrato "
                "próprio: 1) o titular assina, na recepção, a saída desta pessoa do contrato "
                "dele; 2) com a saída assinada, faça o contrato novo."))
        # CPF que JÁ TEM CADASTRO (A1, onda c1): prova a identidade pelo celular DO CADASTRO, como
        # na inclusão. Só então o pedido usa o cadastro (`titular_id`). Sem celular nele, ou com
        # "Não tenho mais esse número", o pedido segue como troca de celular e só com os dados
        # digitados — o termo não sai com o nome de outra pessoa — e passa para o cadastro na
        # aprovação, se o nome conferir.
        prova = bool(paciente) and celular_do_cadastro(paciente.phone)
        adesao = Adesao.create(dict(base, tipo="cadastro",
                                    titular_id=paciente.id if prova else False,
                                    cadastro_existente_id=paciente.id or False))
        resultado["adesao"] = adesao
        if aviso_celular:
            adesao._gz_alertar(aviso_celular)
        if paciente:
            outros = self.env["gz.clinica.paciente.convenio"].sudo().search([
                ("paciente_id", "=", paciente.id), ("tipo_titularidade", "=", "titular")])
            if outros.filtered("ativo"):
                adesao._gz_alertar(_("Já é titular ativo em outro convênio (%s): mudança de "
                                     "cidade ou de cooperativa?") % ", ".join(
                    outros.filtered("ativo").mapped("convenio_id.name")))
            elif outros:
                adesao._gz_alertar(_("Já foi titular e saiu (%s): é uma READESÃO — conferir "
                                     "as regras de volta.") % ", ".join(outros.mapped("convenio_id.name")))
            else:
                adesao._gz_alertar(_("Já é paciente da clínica (sem convênio): na aprovação, o "
                                     "pré-cadastro usa o cadastro existente."))
        if prova:
            resultado.update(encontrado=True, final=so_digitos(paciente.phone)[-4:])
        else:
            resultado["aviso"] = _(
                "Não encontramos o seu cadastro digital. Se você já é cliente da clínica, pode "
                "ter um cadastro em papel ou no sistema antigo — mas o cadastro digital é novo. "
                "Faça agora: leva poucos minutos.")
        return self._gz_pedido_novo_autor(resultado, autor)

    def _gz_pedido_novo_autor(self, resultado, autor):
        """A nota de quem preencheu o contrato pela pessoa (H2), com ele como autor."""
        adesao = resultado["adesao"]
        if adesao and autor:
            adesao.message_post(
                body=_("Contrato preenchido pela recepção por %s.") % autor.name,
                author_id=autor.partner_id.id, message_type="comment",
                subtype_xmlid="mail.mt_note")
        return resultado

    def _gz_marcar_identificada(self):
        """Código certo: o pedido vira "Preenchendo" com o celular provado. Devolve o token."""
        self.ensure_one()
        registro = self.sudo()
        token = secrets.token_urlsafe(24)
        registro.write({"estado": "identificada", "identificada_em": fields.Datetime.now(),
                        "codigo_hash": False, "acesso_hash": self._gz_hash(token),
                        "celular": so_digitos(registro._gz_celular_destino())[-11:],
                        "celular_novo_pendente": False})
        # FW2: o celular conta como confirmado só se o WhatsApp aceitou o envio deste código.
        registro._gz_codigo_confirmado(celular_novo=True)
        if registro.troca_celular:
            registro._gz_alertar(_("Trocou de celular: confirmar a identidade e atualizar o "
                                   "cadastro."))
        return token

    # ── Quem recomeça (onda c1, A5) ───────────────────────────────────
    def _gz_confirmar_codigo(self, codigo):
        """O código da PÁGINA: (pedido, token de acesso).

        Quem recomeça (aba fechada, outro aparelho) e confirma o código NO MESMO CELULAR de um
        pedido "Preenchendo" do mesmo CPF, no mesmo convênio e do mesmo tipo, continua ESSE
        pedido, com o que já tinha salvo: este (só o CPF e o código) sai, e não nasce um segundo
        pedido, um segundo lead nem um "falta pouco" depois de concluído. Os outros "Preenchendo"
        do mesmo CPF e celular (o começo em outra unidade) são encerrados. Celular diferente não
        prova o mesmo dono: segue como pedido próprio (o envio dele encerra os outros,
        `_gz_incluir`)."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_validar_codigo(codigo)
        if not registro.troca_celular:
            # O código chegou ao celular DO CADASTRO (1710c, C1-4): o dono do CPF passa por cima
            # do pedido aberto feito com outro celular (sem a troca confirmada) — encerrado sem
            # mensagem; antes, ele ficava parado até a equipe encerrar o outro (ou 30 dias).
            registro._gz_superar_trocas(registro.cpf, registro._gz_celular_destino(),
                                        _("pela página do autoatendimento"))
        destino = so_digitos(registro._gz_celular_destino())[-11:]
        mesmos = registro._gz_outros_do_cpf(("identificada",)).filtered(
            lambda p: so_digitos(p.celular)[-11:] == destino)
        anterior = mesmos.filtered(
            lambda p: p.convenio_id == registro.convenio_id and p.tipo == registro.tipo
            and p.titular_id == registro.titular_id).sorted("id", reverse=True)[:1]
        if not anterior:
            token = registro._gz_marcar_identificada()
            registro._gz_encerrar_preenchendo(mesmos, registro)
            return registro, token
        token = anterior._gz_continuar_de(registro)
        anterior._gz_encerrar_preenchendo(mesmos - anterior, anterior)
        return anterior, token

    def _gz_outros_do_cpf(self, estados):
        """Os OUTROS pedidos deste CPF nos `estados` dados (em `sudo`)."""
        self.ensure_one()
        if not self.cpf:
            return self.browse()
        return self.sudo().search([("cpf", "=", self.cpf), ("estado", "in", list(estados)),
                                   ("id", "!=", self.id)], order="id desc")

    def _gz_continuar_de(self, novo):
        """Este pedido "Preenchendo" continua no lugar de `novo` (o recomeço, A5): o acesso é o da
        página que acabou de confirmar o código; `novo`, que só tinha o CPF e o código, sai.
        Devolve o token da página."""
        self.ensure_one()
        registro, novo = self.sudo(), novo.sudo()
        token = secrets.token_urlsafe(24)
        registro.write({"acesso_hash": registro._gz_hash(token),
                        "identificada_em": fields.Datetime.now(), "codigo_hash": False,
                        "codigo_tentativas": 0, "celular_final": novo.celular_final,
                        "troca_celular": registro.troca_celular or novo.troca_celular,
                        # FW2: o código confirmado agora é o do `novo` — o resultado dos canais e
                        # o e-mail informado vêm com ele.
                        **{campo: novo[campo] for campo in (
                            "email_codigo", "codigo_enviado_em", "codigo_destinos",
                            "codigo_situacao", "codigo_whatsapp_ok", "codigo_email_ok",
                            "codigo_canais", "codigo_aviso", "codigo_aviso_equipe")},
                        **({"t_email": novo.t_email} if novo.t_email else {})})
        registro._gz_codigo_confirmado()
        if registro.troca_celular:
            registro._gz_alertar(_("Trocou de celular: confirmar a identidade e atualizar o "
                                   "cadastro."))
        registro.message_post(
            body=self.env._("Recomeçado em %s em outro aparelho ou aba: o código foi confirmado de "
                            "novo no mesmo celular, e o pedido continua de onde parou.",
                            registro._gz_hora_local(fields.Datetime.now())),
            message_type="notification", subtype_xmlid="mail.mt_note",
            author_id=self.env.ref("base.partner_root").id)
        novo.unlink()
        return token

    def _gz_encerrar_preenchendo(self, pedidos, valido):
        """Encerra os pedidos "Preenchendo" que ficaram sobrando para o mesmo CPF (A5): o
        "parou no meio" deles não sai mais (a mensagem só vale para "Preenchendo"), o lead sai do
        quadro, e a nota diz qual pedido vale."""
        motivo = self.env._("Encerrado sozinho: o mesmo CPF seguiu no pedido %s.", valido.name)
        for pedido in pedidos.sudo().filtered(lambda p: p.estado == "identificada"):
            pedido.write({"estado": "cancelada", "motivo_pendencia": motivo})
            pedido.message_post(body=motivo, message_type="notification",
                                subtype_xmlid="mail.mt_note",
                                author_id=self.env.ref("base.partner_root").id)
        return True

    # ── Convite pessoal e dados do formulário ─────────────────────────
    @api.model
    def _gz_abrir_por_convite(self, convite, website=None, ip=None):
        """Abre (ou retoma) a solicitação já identificada. Devolve
        (solicitação, token de acesso da página)."""
        convite = convite.sudo()
        adesao = convite.adesao_id if convite.adesao_id.estado == "identificada" else self.browse()
        titular = convite.vinculo_id.paciente_id
        # O convite chega ao celular DO CADASTRO (1710c, C1-4): quem abre prova o celular do
        # dono do CPF e passa por cima do pedido aberto feito com outro celular sem a troca
        # confirmada (encerrado sem mensagem, com nota).
        if not adesao and titular:
            self._gz_superar_trocas(titular.vat, titular.phone, _("pelo convite (link da ficha)"))
        # Já há um pedido da família em andamento (10/10/2026): o convite
        # abre ESSE pedido para alterar, em vez de começar um segundo.
        em_curso = self._gz_em_curso(titular=titular)
        if not adesao and em_curso:
            convite.aberto_em = fields.Datetime.now()
            return em_curso, em_curso._gz_abrir_para_editar()
        # O pedido aberto do MESMO CPF com outro titular (1710c, N4 da reauditoria c1): o
        # pré-cadastro que espera a assinatura ou a conferência. O convite não abre um formulário
        # que o envio recusaria ("Já recebemos um pedido deste CPF"): mostra a situação dele (sem
        # o acesso de alterar), como a página faz com quem digita o CPF.
        em_curso = self._gz_convite_bloqueio(titular)
        if not adesao and em_curso:
            convite.aberto_em = fields.Datetime.now()
            return em_curso, False
        if not adesao:
            # A5: a família já começou pela página, com o código no celular DO CADASTRO (o mesmo
            # aonde o convite foi), e parou: o convite continua ESSE pedido, sem um segundo.
            adesao = self.sudo().search([
                ("estado", "=", "identificada"), ("tipo", "=", "inclusao"),
                ("titular_id", "=", convite.vinculo_id.paciente_id.id),
                ("convenio_id", "=", convite.convenio_id.id), ("troca_celular", "=", False)],
                order="id desc", limit=1)
            if adesao:
                adesao.convite_id = convite
                convite.adesao_id = adesao
        if not adesao:
            vinculo = convite.vinculo_id
            adesao = self.sudo().create({
                "titular_id": vinculo.paciente_id.id, "titular_vinculo_id": vinculo.id,
                "convenio_id": convite.convenio_id.id, "company_id": convite.company_id.id,
                "cpf": re.sub(r"\D", "", vinculo.paciente_id.vat or ""), "estado": "identificada",
                "identificada_em": fields.Datetime.now(), "convite_id": convite.id,
                "website_id": website.id if website else False, "ip": ip,
            })
            convite.adesao_id = adesao
        convite.aberto_em = fields.Datetime.now()
        token = secrets.token_urlsafe(24)
        adesao.sudo().acesso_hash = adesao._gz_hash(token)
        return adesao, token

    @api.model
    def _gz_convite_bloqueio(self, titular):
        """O pedido ABERTO do CPF de `titular` que o convite dele não abre para alterar (1710c, N4
        da reauditoria c1): o de outro titular — o pré-cadastro feito com este CPF, que espera a
        assinatura ou a conferência. O envio de um pedido novo recusaria ("Já recebemos um pedido
        deste CPF"); o convite mostra a situação deste, e o botão da ficha diz à recepção."""
        from .edicao import ESTADOS_ABERTOS     # edicao.py importa deste arquivo
        cpf = so_digitos(titular.vat) if titular else ""
        if len(cpf) != 11:
            return self.browse()
        return self.sudo().search([("cpf", "=", cpf), ("estado", "in", ESTADOS_ABERTOS),
                                   ("titular_id", "!=", titular.id)], order="id desc", limit=1)

    def _gz_info_formulario(self):
        """O que a tela mostra depois do código: no CADASTRO novo, o convênio
        e os preços; na inclusão, a saudação, os dados para conferir (com o
        celular) e a família."""
        self.ensure_one()
        convenio = (self.titular_vinculo_id.convenio_id or self.convenio_id).sudo()
        nome_conv = convenio._gz_adesao_nome_publico() if "gz_adesao_nome" in convenio._fields \
            else convenio.name
        fone = self.celular or ""
        celular = "(%s) %s-%s" % (fone[:2], fone[2:7], fone[7:]) if len(fone) == 11 else fone
        # FL1: só o booleano da chave da unidade (a página tira o "obrigatório" quando desligada).
        filiacao = self._gz_filiacao_obrigatoria()
        # FP1/F7: a data de HOJE na unidade do pedido — a página conta a idade do dependente por
        # ela (CPF obrigatório a partir de 18 anos), a mesma conta do servidor.
        cpf_idade = {"hoje": self._gz_empresa()._gz_hoje().isoformat(),
                     "idade_cpf": IDADE_CPF_OBRIGATORIO}
        if self.tipo == "cadastro":
            return {"cadastro": True, "convenio": nome_conv, "celular": celular,
                    "filiacao_obrigatoria": filiacao, **cpf_idade,
                    # Retomada: com os dados já gravados, segue para os
                    # dependentes; sem eles, volta ao formulário do titular.
                    "titular_salvo": bool(self.t_nome),
                    # Salvar a cada etapa (02/10/2026): a retomada volta com
                    # os dados, e na etapa em que a pessoa parou.
                    "salvos": self._gz_dados_salvos(),
                    # FM2 (21/10/2026): o endereço é livre — nada vem da cidade do convênio
                    # (que pode atender pedaços de outras cidades); o CEP preenche.
                    "cidade": "", "uf": "",
                    "titular": (self.t_nome or "").split()[0] if self.t_nome else "",
                    "dependentes": [],
                    "valor_titular": convenio.valor_mensalidade or 0.0,
                    "valor_dependente": convenio.valor_dependente or 0.0}
        if self.troca_celular:
            # Quem informou um celular NOVO só provou o número novo, e não que
            # é o titular (auditoria de 02/10/2026): bastava saber um CPF para
            # ver nome, e-mail e dependentes de outra pessoa. Até a conferência
            # humana, nenhum dado do cadastro aparece.
            return {"titular": "", "convenio": nome_conv, "dependentes": [],
                    "filiacao_obrigatoria": filiacao, **cpf_idade,
                    "valor_dependente": convenio.valor_dependente or 0.0,
                    "dados": {"nome": "", "email": "", "celular": celular, "trocou": True}}
        # A família pela primitiva única (T5, 12/10/2026): os ativos nesta UC.
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        atuais = Vinculo._gz_vinculos_familia(self.titular_id, convenio) if convenio \
            else Vinculo
        titular = self.titular_id.sudo()
        return {"titular": (titular.name or "").split()[0], "convenio": nome_conv,
                "dependentes": [(v.paciente_id.name or "").split()[0] for v in atuais],
                "filiacao_obrigatoria": filiacao, **cpf_idade,
                "valor_dependente": convenio.valor_dependente or 0.0,
                "dados": {"nome": titular.name or "", "email": titular.email or "",
                          "celular": celular, "trocou": bool(self.troca_celular)}}

    @api.model
    def _cron_recuperar(self, limite=50):
        """Confirmou o código e não enviou: UM lembrete ("parou no meio"), 30 min depois, com o
        link que retoma a MESMA solicitação — pela FILA (`retomada_inclusao` ou
        `retomada_cadastro`; captação: respeita o SAIR e sai na janela da unidade).

        `lembrete_em` é marcado ao registrar a mensagem, na mesma transação (A5: antes era
        marcado ANTES de enviar e a resposta do provedor era ignorada — com o teto da hora cheio,
        o lembrete sumia). Quem envia, e tenta de novo, é a fila; o link nasce no envio."""
        corte = fields.Datetime.now() - timedelta(minutes=30)
        paradas = self.search([("estado", "=", "identificada"), ("identificada_em", "<", corte),
                               ("lembrete_em", "=", False)], limit=limite)
        for _empresa, pedidos in paradas._gz_por_unidade():
            for rec in pedidos:
                try:
                    with self.env.cr.savepoint():
                        rec._gz_programar_retomada()
                except Exception:  # noqa: BLE001 — isolado pelo savepoint; tenta na próxima
                    _logger.exception("GZ autoatendimento: lembrete de %s falhou", rec.name)
        return True

    def _gz_programar_retomada(self):
        """Registra na fila o "parou no meio" deste pedido (um por pedido: a chave é o momento).

        Cadastro novo: só ao celular CONFIRMADO por código (nunca a um número só digitado).
        Inclusão: o link do convite precisa do vínculo ativo do titular. Sem isso não há o que
        lembrar — o pedido fica marcado do mesmo jeito, para a rotina não voltar a ele."""
        self.ensure_one()
        registro = self.sudo()
        from .edicao import ESTADOS_ABERTOS     # edicao.py importa deste arquivo
        if registro.tipo == "cadastro":
            momento, pode = "retomada_cadastro", bool(registro._gz_celular_formatado())
        else:
            momento = "retomada_inclusao"
            pode = bool(registro.titular_vinculo_id.ativo and registro._gz_destino_whatsapp())
        # O CPF já tem outro pedido ENVIADO (A5): "falta pouco para concluir" a quem concluiu
        # confunde, e tocar no link mandaria um segundo pedido.
        pode = pode and not registro._gz_outros_do_cpf(ESTADOS_ABERTOS)
        registro.lembrete_em = fields.Datetime.now()
        if pode:
            registro._gz_avisar(momento)
        return pode

    def _gz_acesso_ok(self, token):
        self.ensure_one()
        return bool(token) and hmac.compare_digest(
            self.sudo().acesso_hash or "", self._gz_hash(token))

    # ── Os dependentes que vêm do site (FN1, 2110b) ───────────────────
    def _gz_validar_dependentes_do_site(self, dependentes):
        """A lista de dependentes que veio da página — o envio (cadastro e inclusão) e a
        alteração do pedido usam esta MESMA regra. Devolve [(dados, vals)] na ordem; recusa
        (UserError) na primeira que não passa: as regras de `_gz_validar` (com a filiação da
        unidade do pedido) e o CPF POR IDADE (FP1/F7: obrigatório a partir dos 18 anos, opcional
        abaixo, com a idade contada na data da UNIDADE do pedido), com os dígitos conferidos,
        diferente do CPF do titular e sem repetir entre os dependentes deste pedido — dois
        menores sem CPF não são "o mesmo CPF". As regras do CPF que já existiam (paciente
        existente, "conferir na recepção"…) seguem na ligação das linhas (`_gz_ligar_linhas`)."""
        self.ensure_one()
        registro = self.sudo()
        Linha = self.env["gz.clinica.adesao.dependente"].sudo()
        filiacao = registro._gz_filiacao_obrigatoria()
        hoje = registro._gz_empresa()._gz_hoje()
        titular = so_digitos(registro.cpf)
        resultado, vistos = [], {}
        for dados in dependentes:
            dados = dados if isinstance(dados, dict) else {}
            vals, erro = Linha._gz_validar(dados, filiacao_obrigatoria=filiacao,
                                           exigir_cpf="por_idade", hoje=hoje)
            if erro:
                raise UserError(erro)
            if not vals["cpf"]:
                resultado.append((dados, vals))      # menor sem CPF: nada a comparar
                continue
            if titular and vals["cpf"] == titular:
                raise UserError(_("O CPF de %s é o mesmo do titular. Confira.") % vals["nome"])
            if vals["cpf"] in vistos:
                raise UserError(_("O mesmo CPF aparece em dois dependentes (%(a)s e %(b)s). "
                                  "Confira.") % {"a": vistos[vals["cpf"]], "b": vals["nome"]})
            vistos[vals["cpf"]] = vals["nome"]
            resultado.append((dados, vals))
        return resultado

    # ── Inclusão ──────────────────────────────────────────────────────
    def _gz_incluir(self, pessoas):
        """Inclui os dependentes pelo caminho comum; o que exige olho humano
        vai para conferência, sem cadastro pela metade."""
        self.ensure_one()
        registro = self.sudo()
        # Envio DUPLO (auditoria de 02/10/2026): dois cliques ou uma nova
        # tentativa da rede criavam o titular duas vezes. A linha da
        # solicitação fica travada até o fim desta transação; a segunda
        # chamada espera e encontra o estado já mudado.
        # Os outros pedidos do MESMO CPF também (A5, onda c1): dois aparelhos enviando ao mesmo
        # tempo não passam os dois pela conferência abaixo. Sempre na ordem do id (sem impasse).
        self.env.cr.execute("""SELECT id FROM gz_clinica_adesao
                                WHERE id = %s OR (cpf IS NOT NULL AND cpf = %s)
                                ORDER BY id FOR UPDATE""", (registro.id, registro.cpf or None))
        registro.invalidate_recordset(["estado"])
        # Um pedido aberto por CPF (A5): quem recomeçou e já enviou o outro não manda um segundo
        # (que travaria na aprovação pelo CPF e duplicaria o lead).
        from .edicao import ESTADOS_ABERTOS     # edicao.py importa deste arquivo
        aberto = registro._gz_outros_do_cpf(ESTADOS_ABERTOS)[:1]
        if aberto:
            raise UserError(_("Já recebemos um pedido deste CPF (%s). Para ver ou alterar, abra "
                              "pelo link que chegou no seu WhatsApp.") % aberto.name)
        if registro.estado != "identificada":
            raise UserError(_("Esta solicitação não está aberta para envio."))
        if registro.tipo == "cadastro" and not registro.titular_vinculo_id:
            registro._gz_cadastrar_titular()      # o titular primeiro (pendente)
        Linha = self.env["gz.clinica.adesao.dependente"].sudo()
        linhas = Linha.browse()
        for pessoa in pessoas:
            linhas |= Linha.create(dict(pessoa, adesao_id=registro.id))
        agora = fields.Datetime.now()
        envio = {"aceite_em": agora, "enviada_em": agora}
        if not registro.primeiro_envio_em:
            envio["primeiro_envio_em"] = agora       # o carimbo estável do funil (F6)
        registro.write(envio)
        if registro.convite_id:
            registro.convite_id.usado_em = fields.Datetime.now()   # uso único
        vinculos, motivos = registro._gz_ligar_linhas(linhas)
        # Inclusão com troca de celular (1710c, C1-1): o termo — com o nome completo e a UC do
        # titular — só nasce depois que a equipe confirma a troca com ele ("Troca de celular
        # confirmada", cadastro.py). Até lá, quem enviou não assina nada em nome de ninguém.
        if vinculos and not registro._gz_troca_a_confirmar():
            try:
                # O termo, para os dependentes aguardando (vínculo inativo não
                # gera termo sozinho). Respeita o "termo automático" da clínica.
                with self.env.cr.savepoint():
                    # No cadastro novo o termo é sempre gerado, e ENTRA no
                    # termo de adesão do titular: a família assina um só.
                    vinculos._gz_termo_novo("inclusao", forcar=registro.tipo == "cadastro")
            except UserError as erro:
                motivos.append(str(erro)[:500])
        registro._gz_apos_inclusao(motivos)
        registro._gz_programar_aviso_titular()
        # Os "Preenchendo" que sobraram do mesmo CPF (outro aparelho, outra unidade) se encerram:
        # nenhum "falta pouco" depois do envio, nenhum segundo pedido pelo link (A5).
        registro._gz_encerrar_preenchendo(registro._gz_outros_do_cpf(("identificada",)), registro)
        return registro

    def _gz_programar_aviso_titular(self):
        """Gancho: o aviso ao titular com o link do pedido (edicao.py)."""
        return False

    def _gz_ligar_linhas(self, linhas):
        """Liga à família as linhas recebidas. O que pede olho humano (CPF de
        paciente já cadastrado, limite do plano, regra que recusou) vai para
        a conferência, sem cadastro pela metade. Devolve (vínculos, motivos)."""
        self.ensure_one()
        registro = self.sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        conferir = linhas.filtered(lambda l: l._gz_ja_cadastrado())
        conferir.write({"situacao": "conferencia",
                        "motivo": _("Já existe um paciente com este CPF: a recepção "
                                    "confere antes de ligar à família.")})
        incluir = linhas - conferir
        motivos = [l.motivo for l in conferir]
        excesso = registro._gz_excede_limite(len(incluir))
        if incluir and excesso:
            incluir.write({"situacao": "conferencia", "motivo": excesso})
            motivos.append(excesso)
            incluir = incluir.browse()
        vinculos = Vinculo.browse()
        if incluir:
            try:
                with self.env.cr.savepoint():
                    # AGUARDANDO APROVAÇÃO (28/09/2026): o OK final é sempre
                    # humano. Inativos até a equipe aprovar; as regras do
                    # plano são conferidas nesse momento, ao ativar.
                    vinculos = Vinculo._gz_incluir_dependentes(
                        registro.titular_vinculo_id, [l._gz_pessoa() for l in incluir],
                        origem="autoatendimento", ativo=False)
                for linha, vinculo in zip(incluir, vinculos):
                    linha.write({"situacao": "aguardando", "partner_id": vinculo.paciente_id.id,
                                 "vinculo_id": vinculo.id, "motivo": False})
                registro.vinculo_ids = [(4, v.id) for v in vinculos]
            except UserError as erro:
                incluir.write({"situacao": "conferencia", "motivo": str(erro)[:500]})
                motivos.append(str(erro)[:500])
                vinculos = Vinculo.browse()
        registro._gz_alertar_dependente_repetido(linhas)
        return vinculos, motivos

    def _gz_alertar_dependente_repetido(self, linhas):
        """Dependente SEM CPF com o mesmo nome e nascimento de alguém já cadastrado (ou já pedido
        em outro pedido aberto): "Possível duplicidade" na linha e em "Para conferir" — o mesmo
        bebê incluído pelo pai e pela mãe viraria dois pacientes (onda c1, M5). Não trava: a
        conferência decide."""
        self.ensure_one()
        for linha in linhas.sudo().filtered(lambda l: not so_digitos(l.cpf) and l.data_nascimento
                                            and l.situacao in ("aguardando", "conferencia")):
            parecidos = linha._gz_parecidos()
            if not parecidos:
                continue
            # "já aparece no pedido …, no cadastro de … e em outra unidade" (1710c: N7, o "em o"
            # da c1; C1-2, outra unidade sem número nem nome).
            onde = parecidos[0] if len(parecidos) == 1 else _("%(a)s e %(b)s") % {
                "a": ", ".join(parecidos[:-1]), "b": parecidos[-1]}
            texto = _("Possível duplicidade: %(n)s (nascido em %(d)s) já aparece %(o)s. "
                      "Confira se não é a mesma pessoa antes de aprovar.") % {
                          "n": linha.nome, "d": linha.data_nascimento.strftime("%d/%m/%Y"),
                          "o": onde}
            if linha.situacao == "aguardando":
                linha.motivo = texto[:250]
            self._gz_alertar(texto)
        return True

    def _gz_excede_limite(self, novos):
        """Confere o limite do plano JÁ no envio: o associado sabe na hora,
        em vez de só na aprovação. A conferência definitiva é ao ativar."""
        self.ensure_one()
        plano = self.titular_vinculo_id.plano_id
        if not novos or not plano or not plano.dependentes_max:
            return False
        # A família pela primitiva única (T5, 12/10/2026), com quem AGUARDA
        # aprovação: o pedido anterior ainda não aprovado também é gente.
        convenio = self.titular_vinculo_id.convenio_id
        na_familia = len(self.env["gz.clinica.paciente.convenio"].sudo()._gz_vinculos_familia(
            self.titular_id, convenio, incluir_pendentes=True)) if convenio else 0
        # Quem está NA CONFERÊNCIA também conta (10/10/2026): a linha sem
        # vínculo (CPF já cadastrado, limite) é gente pedida, e um pedido
        # alterado não pode passar do plano por fora da contagem.
        na_familia += self.env["gz.clinica.adesao.dependente"].sudo().search_count([
            ("adesao_id.titular_id", "=", self.titular_id.id),
            ("adesao_id.estado", "in", ("identificada", "aguardando_assinatura", "pendente")),
            ("situacao", "=", "conferencia"), ("vinculo_id", "=", False),
            ("partner_id", "=", False)])
        if na_familia + novos > plano.dependentes_max:
            return _("O plano %(p)s permite até %(m)s dependente(s); a família já tem "
                     "(ou pediu) %(t)s e pediu mais %(n)s.") % {
                "p": plano.name, "m": plano.dependentes_max, "t": na_familia, "n": novos}
        return False

    def _gz_termo_dos_dependentes(self):
        """O termo que cobre os dependentes incluídos.

        PELOS VÍNCULOS, e não pela data (auditoria de 27/09/2026): o
        `create_date` do Odoo é o horário do INÍCIO da transação — um termo
        criado nela é "anterior" a qualquer `now()` do Python e nunca era
        achado. E, se a família já tinha um termo de inclusão na fila, os
        dependentes novos ENTRAM nele, que é um contrato mais antigo."""
        self.ensure_one()
        if not self.vinculo_ids:
            return self.env["gz.contrato"]
        return self.env["gz.contrato"].sudo().search([
            ("dependente_vinculo_ids", "in", self.vinculo_ids.ids),
            ("estado", "not in", ("cancelado", "recusado", "nao_aplica")),
        ], order="id desc", limit=1)

    def _gz_apos_inclusao(self, motivos):
        """Acha o termo que a inclusão gerou, antecipa o envio e define a
        situação da solicitação."""
        self.ensure_one()
        contrato = self._gz_termo_dos_dependentes()
        if not contrato and self.tipo == "cadastro":
            contrato = self._gz_termo_do_titular()
        if contrato and contrato.envio_pendente and self.sudo().assinatura_papel:
            # FR9: o termo vai ser impresso e assinado à mão — só o documento, sem o gz_sign.
            motivos.extend(self._gz_termo_para_papel(contrato))
        elif contrato and contrato.envio_pendente:
            self._gz_canal_da_assinatura(contrato)   # ao celular CONFIRMADO
            contrato._gz_termo_enviar_agora()   # não espera a rotina: o link sai já
        familia = bool(self.vinculo_ids) or self.tipo == "cadastro"
        if familia and not contrato and not self._gz_troca_a_confirmar():
            motivos.append(_("O termo não foi gerado (confira o modelo do termo de adesão "
                             "e de inclusão nas configurações): confira e aprove."))
        vals = {"contrato_id": contrato.id or False,
                "motivo_pendencia": "\n".join(m for m in motivos if m) or False}
        # NUNCA "concluída" sozinha (28/09/2026): o OK final é humano.
        # Algo a conferir → pendente JÁ (a recepção vê agora, e não só depois
        # da assinatura); senão, com termo, espera a assinatura.
        vals["estado"] = "aguardando_assinatura" if (
            familia and contrato and not motivos) else "pendente"
        self.write(vals)
        self._gz_avisar_envio()

    # ── Avisos: um dono, um prazo, e o sistema sobe o tom ─────────────
    def _gz_empresa(self):
        self.ensure_one()
        return self.company_id or self.website_id.company_id or self.env.company

    def _gz_filiacao_obrigatoria(self):
        """A chave "Nome dos pais obrigatório" (`gz_clinica`, FL1 20/10/2026) da unidade DO
        PEDIDO: a página, a conferência do envio e a alteração pedem os dois nomes só com ela
        ligada."""
        self.ensure_one()
        return bool(self._gz_empresa().sudo().gz_filiacao_obrigatoria)

    def _gz_link(self):
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "")
        return "%s/odoo/clinica-autoatendimento/%s" % (base, self.id)

    def _gz_resumo(self):
        self.ensure_one()
        deps = ", ".join("%s (%s)" % (l.nome, dict(l._fields["situacao"].selection)[l.situacao])
                         for l in self.dependente_ids)
        return {"titular": self.titular_id.name or "", "convenio": self.convenio_id.display_name or "",
                "dependentes": deps, "situacao": dict(self._fields["estado"].selection)[self.estado],
                "motivo": self.motivo_pendencia or ""}

    def _gz_avisar_por_email(self, momento, titulo, texto):
        """Avisar por e-mail (03/10/2026): a central, por TEMPLATE.

        Cada momento ("enviada", "assinado", "atrasada") tem, por unidade,
        chave, template e destinatários (ou a lista padrão). O template é
        editável na tela, e o layout dele (o campo "Layout") veste o miolo
        com a marca. No "termo assinado", o PDF assinado vai anexado; se esse
        momento estiver desligado, vale o "pedido enviado", sem o PDF."""
        self.ensure_one()
        empresa = self._gz_empresa()
        ligado, template, emails = empresa._gz_adesao_momento(momento)
        if momento == "assinado" and not ligado:
            momento = "enviada"
            ligado, template, emails = empresa._gz_adesao_momento(momento)
        if not ligado or not template or not emails:
            return False
        if momento == "assinado" and self.termo_enviado_unidade_em:
            return False                           # uma vez só por solicitação
        valores = {"email_to": ", ".join(emails),
                   "email_from": empresa.email_formatted
                   or self.env["ir.mail_server"].sudo()._get_default_from_address()}
        if momento == "assinado":
            conteudo, nome = self._gz_termo_assinado_pdf()
            if conteudo:
                # FR9: o termo em papel pode ser foto (o tipo vem do documento).
                final = self.contrato_id.sudo()._gz_documento_final() if self.contrato_id else {}
                anexo = self.env["ir.attachment"].sudo().create({
                    "name": nome, "datas": conteudo,
                    "mimetype": final.get("mimetype") or "application/pdf",
                    "res_model": self._name, "res_id": self.id})
                valores["attachment_ids"] = [(4, anexo.id)]
            self.sudo().termo_enviado_unidade_em = fields.Datetime.now()
        template.sudo().with_context(gz_titulo=titulo, gz_texto=texto).send_mail(
            self.id, force_send=False, email_values=valores)
        return True

    def _gz_rotulo_tipo(self):
        """Como a equipe chama o pedido: "Pré-cadastro" (cadastro novo) ou "Pedido de inclusão"
        (A14: o cadastro novo também era chamado de "inclusão")."""
        self.ensure_one()
        return self.env._("Pré-cadastro") if self.tipo == "cadastro" \
            else self.env._("Pedido de inclusão")

    def _gz_dados_aviso(self):
        """As peças dos textos à equipe: T (rótulo com maiúscula), t (minúscula), p (número),
        n (titular), c (convênio), d (dependentes)."""
        self.ensure_one()
        resumo = self._gz_resumo()
        rotulo = self._gz_rotulo_tipo()
        return {"T": rotulo, "t": rotulo[:1].lower() + rotulo[1:], "p": self.name or "",
                "n": self.t_nome or resumo["titular"], "c": resumo["convenio"],
                "d": resumo["dependentes"] or self.env._("nenhum")}

    def _gz_por_unidade(self):
        """[(unidade, pedidos)]: o laço por empresa das rotinas (a unidade de `_gz_empresa`)."""
        grupos = {}
        for rec in self:
            grupos.setdefault(rec._gz_empresa(), []).append(rec.id)
        return [(empresa, self.browse(ids)) for empresa, ids in grupos.items()]

    def _gz_prazo(self, inicio):
        """Fim do prazo (UTC sem fuso) — pelo calendário de trabalho da unidade, se pedido.

        O expediente do calendário ("8h às 12h") é lido no fuso da UNIDADE (`res.company._gz_fuso`,
        A19), não no fuso gravado no calendário: com o calendário em UTC e a unidade em
        America/Sao_Paulo, 15h locais + 2 h eram "amanhã até 7h" (INTA4, 16/10/2026, item A.2).
        `employee_timezone` é o contexto que o `resource.calendar` do Odoo 19 usa para isso
        (`_work_intervals_batch`). Calendário sem expediente (`plan_hours` devolve False): prazo
        corrido."""
        empresa = self._gz_empresa()
        horas = empresa._gz_adesao_prazo_horas_efetivo()
        calendario = empresa.resource_calendar_id
        if empresa.gz_adesao_horario_comercial and calendario:
            fim = calendario.with_context(employee_timezone=empresa._gz_fuso()).plan_hours(
                horas, inicio, compute_leaves=True)
            if fim:
                return fim.replace(tzinfo=None) if fim.tzinfo else fim
            _logger.info("GZ autoatendimento: calendário sem expediente; prazo corrido")
        return inicio + timedelta(hours=horas)

    def _gz_avisar_envio(self, assinado=False):
        """Solicitação enviada: e-mail, notificação e, se pendente, dono e prazo.
        `assinado`: o aviso vem da ASSINATURA do termo (o evento diz qual é o
        momento — antes, isso era deduzido lendo o estado do contrato)."""
        for rec in self.sudo():
            try:
                with self.env.cr.savepoint():
                    rec._gz_avisar_envio_um(assinado)
            except Exception:  # noqa: BLE001 — o pedido do associado já foi aceito
                _logger.exception("GZ autoatendimento: avisos de %s falharam", rec.name)

    def _gz_avisar_envio_um(self, assinado=False):
        """Notificação, e-mail e — na conferência — atividade com prazo e WhatsApp à equipe.

        Os textos dizem o tipo do pedido ("Pré-cadastro"/"Pedido de inclusão", A14). O WhatsApp
        vai pela FILA (`resp_conferir`, um por responsável, na janela local da unidade): nada é
        enviado dentro desta requisição. A chave leva o carimbo do fato (`enviada_em`, "na
        conferência desde"): o mesmo fato não avisa duas vezes; uma nova entrada na conferência
        (assinatura, alteração) avisa de novo."""
        responsaveis = self._gz_empresa()._gz_adesao_responsaveis()
        self.message_subscribe(partner_ids=responsaveis.partner_id.ids)
        r = self._gz_resumo()
        dados = self._gz_dados_aviso()
        # 2611a (decisão delegada pelo dono, 02/11): o pedido "pendente" que AINDA tem termo a
        # assinar (motivo para conferir + termo enviado) não é conferível: nada de prazo, tarefa
        # nem "Conferência atrasada" à equipe até a assinatura (aí este aviso roda de novo, com
        # tudo assinado). Antes, a recepção recebia o alarme e não achava o pedido em aba nenhuma.
        a_assinar = self.estado == "pendente" and not assinado \
            and bool(self._gz_termos_a_assinar())
        if gz_marca(self.env, "gz_corrigida_recepcao"):
            # FP1 (H6): a recepção corrigiu o pedido a pedido da pessoa (o nome de quem corrigiu
            # só vale junto da marca do servidor).
            titulo = self.env._("%s corrigido na recepção", dados["T"])
            texto = self.env._("%(u)s corrigiu na recepção o %(t)s %(p)s de %(n)s (%(c)s). "
                               "Dependentes: %(d)s.",
                               u=self.env.context.get("gz_corrigida_por") or "", **dados)
        elif gz_marca(self.env, "gz_alterada"):
            titulo = self.env._("%s alterado pelo associado", dados["T"])
            texto = self.env._("%(n)s (%(c)s) alterou o %(t)s %(p)s pelo autoatendimento. "
                               "Dependentes: %(d)s.", **dados)
        elif self.estado == "pendente" and (assinado or self.contrato_estado == "assinado"):
            titulo = self.env._("%s para aprovar", dados["T"])
            texto = self.env._("%(n)s (%(c)s) assinou o termo do %(t)s %(p)s. Dependentes: %(d)s. "
                               "Confira e aprove.", **dados)
        elif self.estado == "pendente" and not a_assinar:
            titulo = self.env._("%s para conferir", dados["T"])
            texto = self.env._("%(n)s (%(c)s) enviou o %(t)s %(p)s pelo autoatendimento, e há "
                               "dados para conferir.", **dados)
        else:
            titulo = self.env._("Novo %s pelo autoatendimento", dados["t"])
            texto = self.env._("%(n)s (%(c)s) enviou o %(t)s %(p)s pelo autoatendimento. "
                               "Dependentes: %(d)s. Falta a assinatura do termo.", **dados)
        # Notificação nativa: vai à caixa de entrada (Discuss) dos responsáveis.
        self.message_post(body=texto, subject=titulo, message_type="notification",
                          subtype_xmlid="mail.mt_comment", partner_ids=responsaveis.partner_id.ids,
                          author_id=self.env.ref("base.partner_root").id)
        # Avisar por e-mail (03/10/2026): na ASSINATURA, o momento "termo
        # assinado" (com o PDF); se ele estiver desligado, o "pedido enviado",
        # como antes — nunca os dois para o mesmo fato. Com savepoint PRÓPRIO (M12): um template
        # editado com expressão inválida não leva junto o prazo, a atividade e o WhatsApp.
        self._gz_email_isolado("assinado" if assinado else "enviada", titulo, texto)
        if a_assinar:
            # A alteração que fez nascer um termo a assinar tira o que a conferência anterior
            # deixou (prazo vencido, "atrasada", tarefa): voltam com a assinatura.
            tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
            if self.prazo_em or self.atrasada:
                self.write({"prazo_em": False, "atrasada": False})
            if tipo:
                self.activity_ids.filtered(lambda a: a.activity_type_id == tipo).unlink()
        if self.estado == "pendente" and not a_assinar:
            inicio = self.enviada_em or fields.Datetime.now()
            prazo = self._gz_prazo(inicio)
            self.write({"prazo_em": prazo, "atrasada": False})
            tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
            # O dia do prazo na hora local da UNIDADE (A19), não na do usuário ou do servidor.
            prazo_dia = fields.Date.to_date(self._gz_hora_local(prazo, "%Y-%m-%d"))
            resumo_atividade = self.env._("Conferir %(t)s: %(n)s", **dados)
            for usuario in responsaveis:
                # Já tem a atividade (caso misto: pendente antes, e agora o
                # termo foi assinado)? Atualiza — não duplica.
                existente = self.activity_ids.filtered(
                    lambda a, u=usuario: a.user_id == u and (not tipo or a.activity_type_id == tipo))
                if existente:
                    existente.write({"date_deadline": prazo_dia, "summary": titulo,
                                     "note": html_escape(r["motivo"])})
                    continue
                self.activity_schedule(
                    activity_type_id=tipo.id if tipo else False,
                    summary=resumo_atividade,
                    note=html_escape(r["motivo"]), user_id=usuario.id,
                    date_deadline=prazo_dia)
            # Pela FILA, e não aqui (auditoria de 27/09/2026; A5): isto roda na requisição do
            # associado — um provedor lento travaria a página, e o envio feito antes do commit
            # duplicaria a mensagem se o Odoo repetisse a requisição.
            self._gz_avisar("resp_conferir", chave="resp_conferir:%s" % fields.Datetime.to_string(
                inicio), destinatario="responsavel")

    @api.model
    def _cron_avisos(self, limite=50):
        """Sobras do legado → fila (19.0.5.8.0). Nada é enviado aqui.

        `aviso_whatsapp` (equipe) e `aviso_titular` (associado, edicao.py) estão obsoletos:
        ninguém mais os grava, e a migração post-10 converteu os de antes. O que ainda aparecer
        vira mensagem na fila, como na migração — `resp_conferir:legado` a cada responsável, com
        o texto antigo; `recebido:legado` ao associado só em pedido em andamento (o texto antigo
        levava o link EM CLARO e é descartado: o link nasce no envio) — e o campo é apagado.
        Quem envia é a fila: `_cron_envios` chama esta rotina antes dela."""
        sobras = self.search(
            ["|", ("aviso_whatsapp", "!=", False), ("aviso_titular", "!=", False)], limit=limite)
        for _empresa, pedidos in sobras._gz_por_unidade():
            for rec in pedidos:
                try:
                    with self.env.cr.savepoint():
                        rec._gz_aviso_legado_para_fila()
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: aviso legado de %s não foi para a fila",
                                      rec.name)
                    # Apagado mesmo assim (como na migração): o texto antigo pode levar o link
                    # em claro, e um erro fixo prenderia o pedido na rotina para sempre.
                    with self.env.cr.savepoint():
                        rec.sudo().with_context(gz_sem_crm=MARCA).write(
                            {"aviso_whatsapp": False, "aviso_titular": False})
        return True

    def _gz_aviso_legado_para_fila(self):
        self.ensure_one()
        registro = self.sudo()
        if registro.aviso_titular and registro.estado in ("aguardando_assinatura", "pendente"):
            registro._gz_avisar("recebido", chave="recebido:legado")
        if registro.aviso_whatsapp:
            registro._gz_avisar("resp_conferir", chave="resp_conferir:legado",
                                destinatario="responsavel",
                                contexto={"texto": registro.aviso_whatsapp.strip()})
        registro.with_context(gz_sem_crm=MARCA).write({"aviso_whatsapp": False,
                                                      "aviso_titular": False})

    @api.model
    def _cron_prazo(self, limite=100):
        """Conferência que passou do prazo: sobe o tom, uma vez — notificação e e-mail aos
        responsáveis, e o WhatsApp à equipe pela FILA (`resp_atrasada`, na janela local)."""
        vencidas = self.search([("estado", "=", "pendente"), ("prazo_em", "<", fields.Datetime.now()),
                                ("escalada_em", "=", False)], limit=limite)
        for _empresa, pedidos in vencidas._gz_por_unidade():
            for rec in pedidos:
                try:
                    with self.env.cr.savepoint():
                        rec._gz_escalar_atraso()
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: aviso de atraso de %s falhou", rec.name)
        return True

    def _gz_escalar_atraso(self):
        self.ensure_one()
        dados = self._gz_dados_aviso()
        texto = self.env._("%(T)s %(p)s de %(n)s (%(c)s) parado há %(h)s, fora do prazo.",
                           h=self.parado_ha or self.env._("mais do que o prazo"), **dados)
        chave = "resp_atrasada:%s" % fields.Datetime.to_string(self.prazo_em)
        self.write({"atrasada": True, "escalada_em": fields.Datetime.now()})
        self.message_post(body=texto, subject=self.env._("Conferência atrasada"),
                          message_type="notification", subtype_xmlid="mail.mt_comment",
                          partner_ids=self._gz_empresa()._gz_adesao_responsaveis().partner_id.ids,
                          author_id=self.env.ref("base.partner_root").id)
        self._gz_email_isolado("atrasada", self.env._("Conferência ATRASADA"), texto)
        self._gz_avisar("resp_atrasada", chave=chave, destinatario="responsavel")

    def _gz_email_isolado(self, momento, titulo, texto):
        """O e-mail à unidade (`_gz_avisar_por_email`) num savepoint só dele (onda c1, M12): se
        falhar (template editado com expressão inválida, anexo, servidor), o resto do aviso —
        notificação, prazo, atividade, WhatsApp à equipe — continua, e a falha fica no histórico
        do pedido para quem opera, não só no log."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                return self._gz_avisar_por_email(momento, titulo, texto)
        except Exception as erro:  # noqa: BLE001 — isolado pelo savepoint; vira nota no pedido
            _logger.exception("GZ autoatendimento: e-mail (%s) de %s falhou", momento, self.name)
            self.message_post(
                body=self.env._("O e-mail de aviso à unidade (%(m)s) não saiu: %(e)s. Confira o "
                                "modelo em Definições → Contratos → Autoatendimento do convênio — "
                                "avisos para a equipe → Avisar por e-mail.",
                                m=momento, e=str(erro)[:200]),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=self.env.ref("base.partner_root").id)
            return False

    #: o que, mudando, move o lead no CRM (02/10/2026). FD1 (1710d): também o termo — o alerta de
    #: recusado/vencido e os termos do pedido decidem entre "Assinatura" e "Em conferência"
    #: (`_gz_crm_falta_assinar`); sem eles aqui, o alerta que some depois da assinatura deixava o
    #: lead na "Assinatura" com o pedido na conferência.
    _GZ_CAMPOS_CRM = {"estado", "t_nome", "foto_conta", "foto_documento", "documentos_pendentes",
                      "celular", "titular_id", "termo_alerta", "contrato_id", "termo_ids"}

    def write(self, vals):
        res = super().write(vals)
        if self._GZ_CAMPOS_CRM & set(vals) and not gz_marca(self.env, "gz_sem_crm"):
            self._gz_crm_sincronizar()
        if vals.get("estado") == "concluida":
            self._gz_funil_marcar("aprovado")          # FM2: a medição do funil
        if vals.get("estado") in ("concluida", "cancelada"):
            # O trabalho terminou: a atividade se encerra sozinha, e o
            # alerta de atraso some da lista.
            situacao = dict(self._fields["estado"].selection)[vals["estado"]].lower()
            for rec in self.sudo():
                rec.activity_ids.action_feedback(feedback="Solicitação %s." % situacao)
            atrasadas = self.filtered("atrasada")
            if atrasadas:
                atrasadas.sudo().write({"atrasada": False})
        return res

    def _gz_termo_assinado(self, contratos=None):
        """Assinou: NÃO aprova. Volta para a conferência, com dono e prazo —
        o OK final é sempre humano (28/09/2026).

        `contratos`: os termos que acabaram de ser assinados. Com termo
        complementar (pedido alterado, 10/10/2026), a conferência só começa
        quando TODOS os termos do pedido estão assinados."""
        # Também a pendente (caso misto: havia algo a conferir antes).
        for rec in self.filtered(lambda a: a.estado in ("aguardando_assinatura", "pendente")):
            assinados = contratos if contratos is not None else rec.contrato_id
            rec._gz_marcar_assinados(assinados)
            faltam = (rec._gz_termos() - assinados).filtered(lambda c: c.estado != "assinado")
            if faltam:
                rec.message_post(body=_("Termo %(a)s assinado. Falta assinar: %(f)s.") % {
                    "a": ", ".join(assinados.mapped("display_name")),
                    "f": ", ".join(faltam.mapped("display_name"))})
                continue
            agora = fields.Datetime.now()
            # A hora local da UNIDADE (A19): a assinatura chega pelo usuário público.
            aviso = self.env._("Termo assinado em %s. Confira os dados e clique em \"Aprovar\".",
                               rec._gz_hora_local(agora))
            # `enviada_em` = na conferência desde agora; `assinada_em` = o carimbo estável da
            # entrada na aprovação (F6). `primeiro_envio_em` não muda.
            rec._gz_funil_marcar("assinado")          # FM2: a medição do funil
            rec.write({"estado": "pendente", "enviada_em": agora, "assinada_em": agora,
                       "escalada_em": False, "atrasada": False,
                       "motivo_pendencia": "\n".join(m for m in (aviso, rec.motivo_pendencia) if m)})
            # A ASSINATURA é o evento: o e-mail é o do momento "termo assinado"
            # (com o PDF), e não o do "pedido enviado".
            rec._gz_avisar_envio(assinado=True)

    def _gz_marcar_assinados(self, contratos):
        """Quem está nos termos assinados não precisa assinar de novo."""
        self.ensure_one()
        vinculos = contratos.mapped("dependente_vinculo_ids")
        self.dependente_ids.filtered(
            lambda l: l.assinar_de_novo and l.vinculo_id in vinculos).write({"assinar_de_novo": False})

    @api.model
    def _cron_expirar(self, limite=500):
        """Encerra os pedidos abandonados e limpa o que não precisa ficar (LGPD).

        * Pediu o código e não confirmou em 1 dia: encerrado (nada foi prometido; o código vale
          10 minutos).
        * Confirmou e parou no meio: só depois do que o lembrete PROMETEU (F1) — o link de
          retomada vale `RETOMADA_DIAS` a partir do envio. Fica enquanto o link vale, enquanto o
          lembrete ainda está na fila, e por esses dias depois da confirmação e do lembrete (quem
          já usou o link, que é de uso único, continua no prazo dele). Antes, era encerrado em
          24 h e quem voltava no 2º dia perdia os dados salvos.
        * Encerrado, sem ninguém incluído, criado há mais de 180 dias: apagado (CPF, IP, fotos).
        * Encerrado há mais de 180 dias COM vínculo (o pedido fica no histórico): saem as fotos
          da conta de luz, do documento, a selfie e as dos dependentes (A9).
        * Interesse de outra cidade com mais de 2 anos: apagado."""
        from .cadastro import RETOMADA_DIAS     # cadastro.py importa deste arquivo
        agora = fields.Datetime.now()
        esquecidos = self.search([("estado", "=", "identificando"),
                                  ("create_date", "<", agora - timedelta(days=1))], limit=limite)
        corte = agora - timedelta(days=RETOMADA_DIAS)
        parados = self.search([
            ("estado", "=", "identificada"), ("create_date", "<", corte),
            "|", ("identificada_em", "=", False), ("identificada_em", "<", corte),
            "|", ("lembrete_em", "=", False), ("lembrete_em", "<", corte),
            "|", ("retomada_expira", "=", False), ("retomada_expira", "<", agora),
        ], limit=limite)
        parados = parados.filtered(lambda p: not p.envio_ids.filtered(
            lambda e: e.momento in RETOMADAS and e.estado in ("pendente", "limitado")))
        for _empresa, pedidos in (esquecidos | parados)._gz_por_unidade():
            for rec in pedidos:
                try:
                    with self.env.cr.savepoint():
                        rec.write({"estado": "cancelada"})
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: %s não foi encerrado", rec.name)
        # LGPD (auditoria de 27/09/2026): cancelada SEM ninguém incluído não
        # tem por que guardar CPF, IP e foto de dependente para sempre.
        antigas = agora - timedelta(days=LIMPEZA_DIAS)
        self.search([("estado", "=", "cancelada"), ("vinculo_ids", "=", False),
                     ("create_date", "<", antigas)], limit=limite).unlink()
        # LGPD (A9): com vínculo, o pedido fica (histórico), mas as fotos não.
        for rec in self.browse(self._gz_encerrados_com_fotos(antigas, limite)):
            try:
                with self.env.cr.savepoint():
                    rec._gz_apagar_fotos()
            except Exception:  # noqa: BLE001 — isolado pelo savepoint
                _logger.exception("GZ autoatendimento: fotos de %s não foram apagadas", rec.name)
        # LGPD: interesse de outra cidade (nome e WhatsApp) não fica para
        # sempre — 2 anos bastam para decidir uma expansão.
        self.env["gz.clinica.adesao.interesse"].sudo().search(
            [("create_date", "<", agora - timedelta(days=730))],
            limit=2000).unlink()
        # Obra 0811 (N2b; re-revisão, Menor 6): as cópias de termo e o registro das aberturas,
        # 12 meses
        self.env["gz.clinica.adesao.copia"]._gz_expurgar()
        return True

    @api.model
    def _gz_encerrados_com_fotos(self, corte, limite):
        """Ids dos pedidos ENCERRADOS antes de `corte` que ainda guardam alguma foto (do pedido ou
        de um dependente). Encerrado em = a última mudança de situação no histórico (tracking de
        `estado`); sem histórico, a criação."""
        self.env.flush_all()
        self.env.cr.execute("""
            SELECT a.id
              FROM gz_clinica_adesao a
             WHERE a.estado = 'cancelada' AND a.create_date < %(corte)s
               AND COALESCE((SELECT max(m.date)
                               FROM mail_message m
                               JOIN mail_tracking_value v ON v.mail_message_id = m.id
                               JOIN ir_model_fields f ON f.id = v.field_id
                              WHERE m.model = %(modelo)s AND m.res_id = a.id
                                AND f.model = %(modelo)s AND f.name = 'estado'),
                            a.create_date) < %(corte)s
               AND (EXISTS (SELECT 1 FROM ir_attachment t
                             WHERE t.res_model = %(modelo)s AND t.res_id = a.id
                               AND t.res_field IN %(campos)s)
                    OR EXISTS (SELECT 1
                                 FROM gz_clinica_adesao_dependente d
                                 JOIN ir_attachment t ON t.res_model = %(linha)s
                                                     AND t.res_id = d.id AND t.res_field = 'foto'
                                WHERE d.adesao_id = a.id))
             ORDER BY a.id
             LIMIT %(limite)s""", {
            "corte": corte, "limite": limite, "modelo": self._name,
            "linha": "gz.clinica.adesao.dependente",
            "campos": tuple(campo for campo, _rotulo in self.FOTOS)})
        return [linha[0] for linha in self.env.cr.fetchall()]

    def _gz_apagar_fotos(self):
        """LGPD (A9): tira as fotos do pedido encerrado (conta de luz, documento, selfie) e as dos
        dependentes. O pedido e as linhas ficam (histórico da conferência), com a nota no
        chatter."""
        for rec in self.sudo().with_context(gz_sem_crm=MARCA):
            rec.write(dict({campo: False for campo, _rotulo in rec.FOTOS},
                           **{tipo: False for tipo in rec.TIPO_DO_ARQUIVO.values()}))
            rec.dependente_ids.write({"foto": False})
            rec.message_post(
                body=self.env._("Fotos apagadas (LGPD): pedido encerrado há mais de %s dias. Os "
                                "dados da conferência continuam no histórico.", LIMPEZA_DIAS),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=self.env.ref("base.partner_root").id)
        return True


class GzClinicaAdesaoDependente(models.Model):
    _name = "gz.clinica.adesao.dependente"
    _description = "Dependente informado no autoatendimento"
    _order = "id"
    _rec_name = "nome"

    adesao_id = fields.Many2one("gz.clinica.adesao", required=True, ondelete="cascade", index=True)
    nome = fields.Char(required=True)
    cpf = fields.Char("CPF")
    data_nascimento = fields.Date("Nascimento", required=True)
    # Filiação (19/10/2026, entrega 1910b): obrigatória para o dependente que entra pelo site
    # (`_gz_validar`); vai para o cadastro com os outros dados e sai no Anexo I do termo. Linha
    # anterior à mudança fica sem (não é campo obrigatório no banco). Dado de terceiros (LGPD): só
    # cadastro, conferência e contrato — nada de nota, CRM, WhatsApp ou e-mail.
    nome_mae = fields.Char("Nome da mãe")
    nome_pai = fields.Char("Nome do pai")
    sexo = fields.Selection([("M", "Masculino"), ("F", "Feminino"), ("O", "Outro")])
    parentesco = fields.Selection(PARENTESCO, required=True, default="filho")
    telefone = fields.Char()
    email = fields.Char("E-mail")
    foto = fields.Image("Foto", max_width=1024, max_height=1024)
    situacao = fields.Selection([("novo", "Recebido"), ("aguardando", "Aguardando aprovação"),
                                 ("incluido", "Incluído (aprovado)"),
                                 ("conferencia", "Conferir na recepção"),
                                 ("removido", "Removido pelo associado")],
                                default="novo", required=True)
    motivo = fields.Char("Motivo")
    partner_id = fields.Many2one("res.partner", "Cadastro criado", readonly=True)
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Vínculo criado", readonly=True)
    assinar_de_novo = fields.Boolean(
        "Assinar de novo", readonly=True, copy=False,
        help="Alterado depois da assinatura: entra no termo complementar.")

    def _gz_ja_cadastrado(self):
        """Há outro paciente com este CPF? Ligá-lo sozinho à família de
        outro titular é exatamente o que pede conferência humana."""
        self.ensure_one()
        digitos = so_digitos(self.cpf)
        if len(digitos) != 11:
            return False
        # O cadastro que ESTA linha criou não conta (correção do próprio pedido).
        self.env.cr.execute("""
            SELECT 1 FROM res_partner
             WHERE is_paciente = TRUE AND vat IS NOT NULL AND id != %s
               AND regexp_replace(vat, '\\D', '', 'g') = %s LIMIT 1""",
                            (self.partner_id.id or 0, digitos))
        return bool(self.env.cr.fetchone())

    def _gz_parecidos(self):
        """Onde mais aparece alguém com o MESMO nome (sem acento, maiúsculas, conectivos — a
        regra `tokens_do_nome` do gz_clinica) e o mesmo nascimento desta linha: pacientes ativos
        (fora o cadastro que esta linha criou) e linhas de outros pedidos abertos. Devolve as
        descrições ("no cadastro de …", "no pedido …", "em outra unidade"), no máximo 3 (M5)."""
        self.ensure_one()
        from odoo.addons.gz_clinica.models.uc import tokens_do_nome
        nome = tokens_do_nome(self.nome)
        if not nome or not self.data_nascimento:
            return []
        # Só se cita o que a conferência DESTA unidade pode ver (1710c, C1-2 da auditoria de
        # segurança da c1): o pedido de outra unidade (número) e a pessoa que só aparece lá (nome)
        # viram "em outra unidade". "Da unidade" é o critério das regras da secretária
        # (`res.partner.gz_conferencia_empresa_ids`; pedido sem unidade vale para todas).
        unidade = self.adesao_id.company_id

        def da_unidade(pedido):
            return not unidade or not pedido.company_id or pedido.company_id == unidade

        outra_unidade = _("em outra unidade")
        achados = []
        pacientes = self.env["res.partner"].sudo().search([
            ("is_paciente", "=", True), ("data_nascimento", "=", self.data_nascimento),
            ("id", "!=", self.partner_id.id or 0)], limit=200)
        for paciente in pacientes.filtered(lambda p: tokens_do_nome(p.name) == nome):
            pedidos = self.sudo().search([("partner_id", "=", paciente.id),
                                          ("adesao_id", "!=", self.adesao_id.id)],
                                         limit=20).adesao_id
            pedido = pedidos.filtered(da_unidade)[:1]
            if pedido:
                achados.append(_("no pedido %s") % pedido.name)
            elif not unidade or unidade in paciente.gz_conferencia_empresa_ids:
                achados.append(_("no cadastro de %s") % paciente.name)
            else:
                achados.append(outra_unidade)
        outras = self.sudo().search([
            ("data_nascimento", "=", self.data_nascimento), ("partner_id", "=", False),
            ("adesao_id", "!=", self.adesao_id.id), ("situacao", "in", ("novo", "conferencia")),
            ("adesao_id.estado", "in", ("identificada", "aguardando_assinatura", "pendente"))],
            limit=50)
        for outra in outras.filtered(lambda l: tokens_do_nome(l.nome) == nome):
            achados.append(_("no pedido %s") % outra.adesao_id.name
                           if da_unidade(outra.adesao_id) else outra_unidade)
        return list(dict.fromkeys(achados))[:3]

    def _gz_pessoa(self):
        self.ensure_one()
        digitos = so_digitos(self.cpf)
        return {
            "nome": self.nome, "data_nascimento": self.data_nascimento,
            "nome_mae": self.nome_mae or False, "nome_pai": self.nome_pai or False,
            "sexo": self.sexo, "telefone": self.telefone, "email": self.email,
            "cpf": "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
            if len(digitos) == 11 else False,
            "foto": self.foto,
        }

    @api.model
    def _gz_validar(self, dados, filiacao_obrigatoria=None, exigir_cpf=False, hoje=None):
        """Confere o que veio da página. Devolve (vals, erro).

        `filiacao_obrigatoria` (FL1, 20/10/2026): a chave "Nome dos pais obrigatório" da unidade
        DO PEDIDO (`gz.clinica.adesao._gz_filiacao_obrigatoria`, que quem chama passa); `None` =
        a da empresa ativa. Desligada, a mãe e o pai podem vir em branco; preenchidos, valem as
        mesmas regras de texto.

        `exigir_cpf` (FN1, 2110b): `True` exige o CPF do dependente; `"por_idade"` (FP1/F7, o
        site: cadastro, inclusão e alteração, `gz.clinica.adesao._gz_validar_dependentes_do_site`)
        exige a partir de `IDADE_CPF_OBRIGATORIO` anos completos em `hoje`. Sem exigência, o CPF
        continua opcional (dígitos conferidos quando vem).

        `hoje` (FP1): a data da UNIDADE do pedido (`res.company._gz_hoje`, que quem chama passa);
        `None` = a da empresa ativa. Vale para "nascimento no futuro" e para a idade — nunca a
        data do servidor (UTC), que perto da meia-noite já é o dia seguinte."""
        if filiacao_obrigatoria is None:
            filiacao_obrigatoria = self.env.company.sudo().gz_filiacao_obrigatoria
        if hoje is None:
            hoje = self.env.company._gz_hoje()
        # A limpeza dos nomes do `gz_clinica` também no nome do dependente (FF2, G1-B2): só texto
        # (lista ou dicionário davam erro 500), sem invisíveis, e o controle (NUL: erro 500) recusado.
        nome = filiacao_limpa(dados.get("nome"))
        if len(nome) < 5 or " " not in nome or tem_controle(nome):
            return None, _("Informe o nome completo do dependente.")
        try:
            nascimento = fields.Date.to_date(dados.get("data_nascimento"))
        except (TypeError, ValueError):
            nascimento = None
        if not nascimento or nascimento > hoje or nascimento.year < 1900:
            return None, _("Data de nascimento inválida para %s.") % nome
        cpf = dados.get("cpf")
        cpf = so_digitos(cpf) if isinstance(cpf, str) else ""
        if not cpf and exigir_cpf == "por_idade":
            if idade_em(nascimento, hoje) >= IDADE_CPF_OBRIGATORIO:
                return None, _("Informe o CPF de %(n)s: a partir de %(i)s anos, o CPF é "
                               "obrigatório.") % {"n": nome, "i": IDADE_CPF_OBRIGATORIO}
        elif not cpf and exigir_cpf:
            return None, _("Informe o CPF de %s.") % nome
        if cpf and not cpf_valido(cpf):
            return None, _("CPF inválido para %s. Confira os números.") % nome
        if dados.get("sexo") not in (None, "", "M", "F", "O"):
            return None, _("Sexo inválido.")
        if dados.get("parentesco") not in dict(PARENTESCO):
            return None, _("Informe o parentesco de %s.") % nome
        # Filiação (1910b): os DOIS nomes, com a regra de texto do `gz_clinica` (aparar espaços,
        # sem números, até FILIACAO_MAX). Obrigatórios só com a chave da unidade ligada (FL1);
        # desligada, em branco vale ("Não informado" no termo). Quem não tem o dado escreve o caso.
        # G1-B2 (FF2): o que não é texto (dicionário, lista, número, verdadeiro) é recusado com a
        # frase de sempre — nunca `str()` de objeto no cadastro e no Anexo I.
        filiacao = {}
        for chave, rotulo in (("nome_mae", _("nome da mãe")), ("nome_pai", _("nome do pai"))):
            de_quem = _("%(r)s de %(n)s") % {"r": rotulo, "n": nome}
            problema = filiacao_tipo_problema(self.env, dados.get(chave), de_quem)
            if problema:
                return None, problema
            texto = filiacao_limpa(dados.get(chave))
            if not texto and not filiacao_obrigatoria:
                filiacao[chave] = False
                continue
            if not texto:
                return None, _("Informe o %(r)s de %(n)s (se não souber, escreva \"Não "
                               "declarado\").") % {"r": rotulo, "n": nome}
            problema = filiacao_problema(self.env, texto, de_quem)
            if problema:
                return None, problema
            filiacao[chave] = texto
        foto = dados.get("foto") or False
        if foto:
            foto = foto.split(",", 1)[-1]   # aceita "data:image/...;base64,"
            if len(foto) > 4 * 1024 * 1024:
                return None, _("A foto de %s passa de 3 MB.") % nome
        return {"nome": nome, "data_nascimento": nascimento, "cpf": cpf or False,
                "nome_mae": filiacao["nome_mae"], "nome_pai": filiacao["nome_pai"],
                "sexo": dados.get("sexo") or False, "parentesco": dados["parentesco"],
                "telefone": (dados.get("telefone") or "")[:30] or False,
                "email": (dados.get("email") or "")[:120] or False,
                "foto": foto}, None


# -*- coding: utf-8 -*-
"""Termos automáticos da clínica.

A recepção faz o de sempre (vincular, incluir, excluir, cancelar); o termo
certo nasce sozinho e é enviado ao titular logo depois da gravação. Nada
espera assinatura, e nada falha por causa do termo: sem contato para
envio, a operação acontece e o termo fica marcado para reenviar.
"""
import base64
import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_base.models.gz_extensao import gz_despacho
from odoo.addons.gz_clinica.models.contato import cpf_valido, primeiro_nome
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca, gz_na_carga_do_modulo

_logger = logging.getLogger(__name__)

EVENTOS = ("adesao", "inclusao", "exclusao", "cancelamento")
PADRAO_AUTOMATICO = {"adesao": True, "inclusao": True, "exclusao": False,
                     "cancelamento": True}
TIPO_DO_EVENTO = {e: "gz_contratos_clinica.tipo_termo_%s" % e for e in EVENTOS}
#: As marcas do servidor que calam o termo automático (FF3c: a sentinela, `gz_clinica/models/gz_marcas.py`):
#: a remessa da cooperativa, o caminho de gravação de sistema do vínculo (transferência, readesão,
#: troca de plano, o autoatendimento), a cascata do titular (o termo de cancelamento já cobre os
#: dependentes) e a aprovação do autoatendimento (o termo já foi assinado).
MARCAS_SEM_TERMO = ("gz_remessa", "gz_transferencia", "gz_termo_cascata", "gz_termos_desligados")
#: Q65 (correção 2 da obra 0512): o termo da saída assinada pelo próprio dependente leva o CPF de
#: quem assina — sem CPF válido no cadastro, o termo não nasce (a janela do balcão pede o CPF antes)
TEXTO_CPF_DO_ASSINANTE = ("%s assina a própria saída, e o termo leva o CPF de quem assina: "
                          "complete o CPF dele(a) antes de gerar o termo.")


def _parametro(env, chave, padrao=""):
    return env["ir.config_parameter"].sudo().get_param(
        "gz_termos." + chave, padrao)


class ResConfigSettingsTermos(models.TransientModel):
    _inherit = "res.config.settings"

    gz_termo_adesao_modelo_id = fields.Many2one(
        "gz.contrato.modelo", string="Termo de adesão",
        config_parameter="gz_termos.adesao_modelo_id",
        help="Texto enviado ao titular quando ele entra no convênio.")
    gz_termo_inclusao_modelo_id = fields.Many2one(
        "gz.contrato.modelo", string="Termo de inclusão",
        config_parameter="gz_termos.inclusao_modelo_id",
        help="Texto enviado ao titular quando dependentes são incluídos.")
    gz_termo_exclusao_modelo_id = fields.Many2one(
        "gz.contrato.modelo", string="Termo de exclusão",
        config_parameter="gz_termos.exclusao_modelo_id",
        help="Texto enviado ao titular quando um dependente sai.")
    gz_termo_cancelamento_modelo_id = fields.Many2one(
        "gz.contrato.modelo", string="Termo de cancelamento",
        config_parameter="gz_termos.cancelamento_modelo_id",
        help="Texto enviado ao titular quando o contrato é cancelado.")
    gz_termo_adesao_auto = fields.Boolean(
        string="Enviar o termo de adesão automaticamente")
    gz_termo_inclusao_auto = fields.Boolean(
        string="Enviar o termo de inclusão automaticamente")
    gz_termo_exclusao_auto = fields.Boolean(
        string="Enviar o termo de exclusão automaticamente")
    gz_termo_cancelamento_auto = fields.Boolean(
        string="Enviar o termo de cancelamento automaticamente")

    def get_values(self):
        res = super().get_values()
        for evento in EVENTOS:
            res["gz_termo_%s_auto" % evento] = _parametro(
                self.env, evento + "_auto",
                str(PADRAO_AUTOMATICO[evento])) == "True"
        return res

    def set_values(self):
        super().set_values()
        icp = self.env["ir.config_parameter"].sudo()
        for evento in EVENTOS:
            icp.set_param("gz_termos.%s_auto" % evento, "True" if self[
                "gz_termo_%s_auto" % evento] else "False")


class GzContratoTermo(models.Model):
    _inherit = "gz.contrato"

    envio_pendente = fields.Boolean(
        readonly=True, copy=False, index=True,
        help="Aguardando a rotina que gera e envia o termo.")
    envio_erro = fields.Char(
        readonly=True, copy=False,
        help="Por que o termo não pôde ser enviado (ex.: sem contato). Gravado só pelo envio.")

    # FE3 (19/10/2026, E2-4): o motivo de o termo não ter saído vira aviso à equipe da unidade
    # ("Termo não gerado", no autoatendimento) — e era gravável pela recepção pelo RPC: o texto de
    # quem gravou entrava na atividade, dentro da frase do sistema. Agora só o envio o grava (em
    # `sudo`), e o aviso parte do próprio envio (`_gz_termo_envio_falhou`), não da gravação.
    def _gz_envio_erro_so_pelo_envio(self, vals):
        if "envio_erro" in vals and not self.env.su:
            raise AccessError(_(
                "O motivo de o termo não ter saído é gravado só pelo envio do termo — nunca à "
                "mão."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gz_envio_erro_so_pelo_envio(vals)
        contratos = super().create(vals_list)
        if not self.env.su and contratos.sudo().filtered("envio_erro"):
            # FE3b (E3-1): o `default_envio_erro` do contexto (e o `ir.default`) entra depois da
            # conferência do `vals` — confere-se o contrato criado.
            self._gz_envio_erro_so_pelo_envio({"envio_erro": True})
        return contratos

    def write(self, vals):
        self._gz_envio_erro_so_pelo_envio(vals)
        return super().write(vals)

    @api.private
    def _gz_assinar_em_papel(self, documento, nome_arquivo):
        """FR9: assinado em papel, o termo sai da fila do envio (a rotina não o manda ao gz_sign)."""
        resultado = super()._gz_assinar_em_papel(documento, nome_arquivo)
        self.sudo().write({"envio_pendente": False, "envio_erro": False})
        return resultado

    def _gz_termo_envio_falhou(self, motivo):
        """Gancho: o termo não saiu. `motivo` é o texto do servidor (o erro do envio), o mesmo
        gravado em `envio_erro`. Chamado só por `_gz_termo_enviar_agora`, em `sudo`. Aqui, nada
        (a recepção vê o motivo no convênio do paciente); o autoatendimento avisa a equipe."""
        return True

    def _gz_sign_assunto(self):
        """Para o associado: "Termo de adesão — CERMOFUL". O número fica
        no PDF, onde é registro."""
        self.ensure_one()
        if self.vinculo_id:
            return "%s — %s" % (self.tipo_id.name,
                                self.vinculo_id.convenio_id.name)
        return super()._gz_sign_assunto()

    @api.model
    def _cron_gz_termos_enviar(self, limite=50):
        for contrato in self.sudo().search([("envio_pendente", "=", True)],
                                           limit=limite, order="id"):
            with self.env.cr.savepoint():
                contrato._gz_termo_enviar_agora()

    def _gz_termo_enviar_agora(self):
        """Gera o PDF, cria o pedido e envia. Erro vira aviso, não falha.

        Obra 0811 (ENG-CONTATO §2.12, BUG-08): antes de tudo, o termo que não pode ir agora ao
        associado pelo link (`_gz_termo_bloqueio_envio`, `models/contato_ponte.py`: o de alto
        impacto do titular que trocou o contato há menos de 7 dias, ou a pessoa com as mensagens
        suspensas) não cria pedido nem sai — o motivo fica em `envio_erro`, que a área mostra."""
        self.ensure_one()
        contrato = self.sudo()
        try:
            with self.env.cr.savepoint():
                bloqueio = contrato._gz_termo_bloqueio_envio()
                if bloqueio:
                    raise UserError(bloqueio)
                if contrato.estado == "rascunho":
                    contrato.action_gerar_documento()
                if contrato.estado == "gerado":
                    contrato.action_criar_pedido_assinatura()
                pedido = contrato.request_id
                if contrato.create_uid and contrato.create_uid._is_internal():
                    pedido.responsavel_id = contrato.create_uid
                if pedido.state == "rascunho":
                    pedido.action_enviar()
            contrato.write({"envio_pendente": False, "envio_erro": False})
        except Exception as erro:  # noqa: BLE001 — vira aviso na recepção
            _logger.info("GZ Termos: %s não enviado: %s", contrato.name, erro)
            motivo = str(erro)[:200]
            contrato.write({"envio_pendente": False, "envio_erro": motivo})
            try:
                with self.env.cr.savepoint():
                    contrato._gz_termo_envio_falhou(motivo)
            except Exception:  # noqa: BLE001 — o aviso não derruba o envio (já é um erro)
                _logger.exception("GZ Termos: aviso de termo não enviado falhou em %s",
                                  contrato.name)


class PacienteConvenioTermos(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ── a empresa do documento do vínculo (FE2, 19/10/2026, E1-2) ──────
    # O vínculo (`gz_clinica`) não tem `company_id`: o aceite antigo por assinatura
    # (`action_gz_aceite_assinatura`) criava o pedido na empresa ATIVA e selava o termo de um
    # convênio da MFU com o certificado da FOR. A ponte responde ao gancho do `gz_sign`
    # (`gz.sign.servico._gz_empresa_da_origem`) com a mesma regra dos termos (`_gz_termo_criar`).
    def _gz_sign_empresa(self):
        """A "Filial que atende" do convênio; sem ela, a empresa do titular."""
        self.ensure_one()
        vinculo = self.sudo()
        return (vinculo.convenio_id.convenio_company_id
                or vinculo.paciente_id.company_id or self.env["res.company"])

    def _gz_termo_pdf(self):
        """O termo antigo sai com o cabeçalho da empresa do convênio, não da ativa — o texto e o
        selo do mesmo documento são da mesma empresa."""
        empresa = self._gz_sign_empresa() if len(self) == 1 else self.env["res.company"]
        if empresa and empresa != self.env.company:
            return super(PacienteConvenioTermos, self.with_company(empresa))._gz_termo_pdf()
        return super()._gz_termo_pdf()

    gz_contrato_ids = fields.One2many(
        "gz.contrato", "vinculo_id", string="Termos",
        help="Termos deste convênio (adesão, inclusões, cancelamento).")
    gz_termo_situacao = fields.Selection([
        ("nenhum", "—"), ("enviando", "Enviando"),
        ("aguardando", "Aguardando titular"), ("assinado", "Assinado"),
        ("recusado", "Recusado"), ("sem_contato", "Sem contato para envio"),
    ], string="Termo", compute="_compute_gz_termo",
        help="Situação do termo deste vínculo.")
    gz_termo_detalhe = fields.Char(string="Detalhe do termo",
                                   compute="_compute_gz_termo")
    gz_termo_contrato_id = fields.Many2one("gz.contrato",
                                           compute="_compute_gz_termo")

    # ── qual termo vale para este vínculo ────────────────────────────
    def _gz_evento_atual(self):
        titular = self.tipo_titularidade == "titular"
        if self.ativo:
            return "adesao" if titular else "inclusao"
        return "cancelamento" if titular else "exclusao"

    def _gz_contratos_do_evento(self, evento):
        Contrato = self.env["gz.contrato"].sudo()
        tipo = self.env.ref(TIPO_DO_EVENTO[evento], raise_if_not_found=False)
        if not tipo:
            return Contrato
        tipos = tipo
        if evento == "inclusao":
            tipos |= self.env.ref(TIPO_DO_EVENTO["adesao"])
        dominio = [("tipo_id", "in", tipos.ids)]
        if evento in ("adesao", "cancelamento"):
            dominio.append(("vinculo_id", "=", self.id))
        else:
            dominio.append(("dependente_vinculo_ids", "in", self.ids))
        return Contrato.search(dominio, order="id desc")

    @api.depends("ativo", "tipo_titularidade", "aceite_estado")
    def _compute_gz_termo(self):
        for vinculo in self:
            if not vinculo.id:
                vinculo.gz_termo_situacao = "nenhum"
                vinculo.gz_termo_detalhe = False
                vinculo.gz_termo_contrato_id = False
                continue
            contrato = vinculo._gz_contratos_do_evento(
                vinculo._gz_evento_atual()).filtered(
                lambda c: c.estado != "cancelado")[:1]
            situacao, detalhe = "nenhum", False
            if contrato.envio_erro:
                situacao, detalhe = "sem_contato", contrato.envio_erro
            elif contrato.envio_pendente:
                situacao = "enviando"
            elif contrato.estado in ("rascunho", "gerado"):
                detalhe = _("Termo impresso, sem assinatura eletrônica")
            elif contrato.estado == "em_assinatura":
                situacao = "aguardando"
                if contrato.request_id.enviado_em:
                    detalhe = _("Enviado em %s") % vinculo._gz_data(
                        contrato.request_id.enviado_em)
            elif contrato.estado == "assinado":
                situacao = "assinado"
                if contrato.data_assinatura and contrato.assinatura_meio == "papel":
                    # FR9: o termo impresso e assinado à mão, com o papel anexado
                    detalhe = _("Assinado em papel (anexo) em %s") % vinculo._gz_data(
                        contrato.data_assinatura)
                elif contrato.data_assinatura:
                    detalhe = _("Assinado em %s") % vinculo._gz_data(
                        contrato.data_assinatura)
            elif contrato.estado == "recusado":
                situacao = "recusado"
            elif vinculo.tipo_titularidade == "titular" and vinculo.ativo \
                    and vinculo.aceite_estado == "aceito":
                situacao, detalhe = "assinado", _("Aceite registrado")
            vinculo.gz_termo_situacao = situacao
            vinculo.gz_termo_detalhe = detalhe
            vinculo.gz_termo_contrato_id = contrato

    def _gz_data(self, momento):
        return fields.Datetime.context_timestamp(self, momento).strftime(
            "%d/%m/%Y %H:%M")

    # ── gatilhos ─────────────────────────────────────────────────────
    def _gz_termos_ignorar(self):
        """A gravação vem de um caminho que não gera termo (remessa, transferência, cascata do
        titular, aprovação do autoatendimento, carga de módulo, importação)?

        F2-M1 (FF3, 19/10/2026): as marcas só valem no caminho do SERVIDOR (`sudo`). Elas vêm do
        contexto, e o contexto de uma RPC é do cliente: com `gz_transferencia` (ou qualquer outra),
        a recepção incluía, excluía ou cancelava sem o termo — a prova da família. Quem marca de
        dentro grava em `sudo` (`gz_clinica`: `vinculo_contrato.py`, a remessa; o
        `gz_clinica_adesao`: a aprovação e o cadastro; a cascata, aqui embaixo, corre no `sudo` do
        `gz_clinica`; a carga de módulo é do `SUPERUSER_ID`).

        FF3B (19/10/2026, 1910b): a importação pela tela (`import_file`, posto pelo `base_import`
        como o usuário que importa — não é `sudo`) vale também para o ADMINISTRADOR DO SISTEMA
        (`base.group_system`, quem já pode desligar os termos nas Configurações): uma carga dele
        mandaria um termo a cada família de uma vez, e mensagem enviada não se desfaz. Recepção e
        gestor com `import_file` — pela importação ou forjado por RPC — continuam gerando o termo; as
        outras marcas continuam só em `sudo`.

        FF3c (19/10/2026, 1910b): o `sudo` não bastava — um botão que eleva a `sudo` ("Cancelar
        contrato", a remessa, a aprovação da solicitação do portal) leva junto o contexto de quem
        apertou, e a marca forjada chegava com `su`. Agora:
        * as marcas da suíte (`MARCAS_SEM_TERMO`) valem só com a sentinela do servidor (`MARCA`) —
          e em `sudo`, como antes; a da remessa passou a ser `gz_remessa` (era `gz_origem="remessa"`);
        * `install_mode` (posto pelo `convert.py` do Odoo) vale só para o usuário do sistema
          (`gz_na_carga_do_modulo`, a regra do `gz_clinica`);
        * `import_file` (posto pelo `base_import` do Odoo) vale só quando o USUÁRIO real é o
          administrador do sistema — o `sudo` mantém o usuário (`odoo/orm/models.py`, `sudo`: "does
          not change the current user"), então a recepção que aperta "Cancelar contrato" com
          `import_file` forjado continua gerando o termo."""
        env = self.env
        if gz_na_carga_do_modulo(env):
            return True
        if env.context.get("import_file") and env.user.has_group("base.group_system"):
            return True
        return bool(env.su and any(gz_marca(env, chave) for chave in MARCAS_SEM_TERMO))

    @api.model_create_multi
    def create(self, vals_list):
        vinculos = super().create(vals_list)
        if not vinculos._gz_termos_ignorar():
            ativos = vinculos.filtered("ativo")
            ativos._gz_termo_novo("adesao")
            ativos._gz_termo_novo("inclusao")
        return vinculos

    def write(self, vals):
        entrando = saindo = self.browse()
        if "ativo" in vals:
            if vals["ativo"]:
                entrando = self.filtered(lambda v: not v.ativo)
            else:
                saindo = self.filtered("ativo")
        registro = self
        if saindo.filtered(lambda v: v.tipo_titularidade == "titular"):
            # Os dependentes caem DENTRO desta gravação: o termo de
            # cancelamento já os cobre, sem termos de exclusão avulsos.
            registro = self.with_context(gz_termo_cascata=MARCA)
        resultado = super(PacienteConvenioTermos, registro).write(vals)
        if not self._gz_termos_ignorar():
            entrando._gz_termo_novo("adesao")
            entrando._gz_termo_novo("inclusao")
            saindo._gz_termo_cancelar_pendentes()
            saindo._gz_termo_novo("cancelamento")
            saindo._gz_termo_novo("exclusao")
        return resultado

    # API em Python (o assistente de transferência chama), não RPC: recebe um REGISTRO e cancela
    # termos em `sudo`. `@api.private` (varredura de RPC da auditoria de 16/10/2026) vale para o
    # método inteiro — o `call_kw` confere a marca em toda a herança.
    @api.private
    def gz_transferir_titularidade(self, novo, antigo_fica="sai", motivo=False, **dados):
        """O que perdeu o sentido (os termos ainda sem assinatura do contrato do titular antigo) é
        cancelado. O2B (C5, D7): o novo titular ASSINOU ANTES — o termo de adesão dele nasce já
        "assinado em papel" com o documento que o núcleo exigiu (o mesmo do aceite), nunca "a
        assinar" depois do fato. É o comprovante da "Troca de titular" no relatório à cooperativa."""
        resultado = super().gz_transferir_titularidade(novo, antigo_fica, motivo, **dados)
        if not self._gz_termos_ignorar():
            pendentes = self.env["gz.contrato"].sudo().search([
                ("vinculo_id", "=", self.id),
                ("estado", "in", ("rascunho", "gerado", "em_assinatura"))])
            for contrato in pendentes:
                contrato.envio_pendente = False
                contrato.action_cancelar()
            if dados.get("termo_novo"):
                novo._gz_termo_adesao_assinado_antes(dados["termo_novo"],
                                                     dados.get("termo_novo_nome"))
        return resultado

    # O5B (onda 5; D1, cenário 6b): a troca para OUTRA cooperativa. O titular assinou ANTES o termo de
    # adesão da cooperativa nova (a autorização de débito na UC nova): é o MESMO caminho do O2B — o
    # termo de adesão (`tipo_termo_adesao`) nasce já "assinado em papel" com o documento que o núcleo
    # exigiu (e que virou o aceite), agora com os dependentes que foram junto. Nenhum efeito novo.
    @api.private
    def gz_trocar_convenio(self, novo_convenio, nova_uc=None, termo=None, termo_nome=None,
                           motivo=None):
        novo = super().gz_trocar_convenio(novo_convenio, nova_uc, termo=termo,
                                          termo_nome=termo_nome, motivo=motivo)
        if termo and not self._gz_termos_ignorar():
            novo.sudo()._gz_termo_adesao_assinado_antes(
                termo, termo_nome or "termo_adesao_troca.pdf",
                dependentes=novo.sudo()._gz_vinculos_familia(novo.sudo().paciente_id,
                                                             novo.sudo().convenio_id))
        return novo

    @api.private
    def _gz_troca_convenio_frases(self, dados):
        """O popup diz também o que sai para a cooperativa antiga: o termo de cancelamento automático
        (o mesmo de qualquer cancelamento), quando o envio está ligado."""
        frases = super()._gz_troca_convenio_frases(dados)
        if self._gz_termo_automatico("cancelamento"):
            frases.append(_("o termo de cancelamento de %s vai para a assinatura do titular (a "
                            "prova para a cooperativa antiga)") % self.sudo().convenio_id.display_name)
        return frases

    @api.private
    def _gz_termo_adesao_assinado_antes(self, termo_b64, nome, dependentes=None):
        """O2B: o termo de adesão do novo titular, assinado em papel ANTES da transferência
        (`_gz_assinar_em_papel`: o efeito registra o aceite, que o núcleo já registrou — não
        duplica). Sem modelo configurado ou com arquivo que o termo não aceita, fica só o aceite do
        núcleo (com o documento) e uma nota: a transferência não volta atrás por isso.
        O5B: `dependentes` (os vínculos que foram junto na troca de cooperativa) entram no termo."""
        self.ensure_one()
        for contrato in self._gz_termo_novo("adesao", forcar=True):
            if dependentes:
                contrato.sudo().with_context(gz_contrato_interno=True).write(
                    {"dependente_vinculo_ids": [(4, d.id) for d in dependentes]})
            try:
                with self.env.cr.savepoint():
                    contrato.sudo()._gz_assinar_em_papel(
                        base64.b64decode(termo_b64), nome or "termo_novo_titular.pdf")
            except (UserError, ValueError, TypeError) as erro:
                _logger.info("GZ Termos: termo %s do novo titular não marcado como assinado: %s",
                             contrato.name, erro)
                contrato.message_post(body=_(
                    "O termo assinado antes da transferência não pôde ser anexado aqui (%s). O "
                    "aceite do titular está registrado no convênio com o documento.") % erro,
                    subtype_xmlid="mail.mt_note")

    def _gz_termo_novo(self, evento, forcar=False):
        """Cria o termo do evento para estes vínculos e agenda o envio."""
        titular_do_evento = evento in ("adesao", "cancelamento")
        alvo = self.filtered(lambda v: (v.tipo_titularidade == "titular") ==
                             titular_do_evento)
        if not alvo:
            return self.env["gz.contrato"]
        if not forcar and _parametro(self.env, evento + "_auto", str(
                PADRAO_AUTOMATICO[evento])) != "True":
            return self.env["gz.contrato"]
        tipo = self.env.ref(TIPO_DO_EVENTO[evento], raise_if_not_found=False)
        modelo = self.env["gz.contrato.modelo"].sudo().browse(int(
            _parametro(self.env, evento + "_modelo_id", "0") or 0)).exists()
        versao = modelo.versao_atual_id
        if not tipo or not versao:
            return self.env["gz.contrato"]
        criados = self.env["gz.contrato"]
        if titular_do_evento:
            grupos = [(v, self.browse()) for v in alvo]
        else:
            por_titular = {}
            for dep in alvo:
                por_titular.setdefault((dep.titular_id.id, dep.convenio_id.id),
                                       self.browse())
                por_titular[(dep.titular_id.id, dep.convenio_id.id)] |= dep
            grupos = []
            for (titular_id, convenio_id), deps in por_titular.items():
                titular_v = self.sudo().search([
                    ("paciente_id", "=", titular_id),
                    ("convenio_id", "=", convenio_id),
                    ("tipo_titularidade", "=", "titular")], limit=1)
                if titular_v:
                    grupos.append((titular_v, deps))
        for titular_v, deps in grupos:
            try:
                with self.env.cr.savepoint():
                    criados |= self._gz_termo_criar(tipo, versao, titular_v,
                                                    deps)
            except Exception as erro:  # noqa: BLE001 — nunca trava a recepção
                _logger.info("GZ Termos: %s de %s não criado: %s", evento,
                             titular_v.paciente_id.name, erro)
                titular_v.paciente_id.sudo().message_post(
                    body=_("O termo (%(e)s) não pôde ser gerado: %(m)s. "
                           "Corrija o cadastro e use \"Reenviar termo\".")
                    % {"e": evento, "m": erro}, subtype_xmlid="mail.mt_note")
        if criados:
            cron = self.env.ref("gz_contratos_clinica.cron_gz_termos_enviar",
                                raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger()
        return criados

    def _gz_termo_criar(self, tipo, versao, titular_v, deps):
        Contrato = self.env["gz.contrato"].sudo()
        # SÓ NA INCLUSÃO (26/09/2026): a junção valia também para a
        # EXCLUSÃO, e o dependente que SAÍA era acrescentado ao termo de
        # adesão pendente — a família assinaria um documento incluindo quem
        # acabou de sair, e o termo de exclusão nunca nascia.
        inclusao = self.env.ref(TIPO_DO_EVENTO["inclusao"],
                                raise_if_not_found=False)
        if deps and tipo == inclusao:
            # Termo da família ainda na fila (adesão ou inclusão): os novos
            # dependentes entram nele — família nova recebe um termo só.
            aberto = Contrato.search([
                ("tipo_id", "in", (tipo | self.env.ref(
                    TIPO_DO_EVENTO["adesao"])).ids),
                ("vinculo_id", "=", titular_v.id),
                ("envio_pendente", "=", True), ("estado", "=", "rascunho")],
                order="id", limit=1)
            if aberto:
                aberto.with_context(gz_contrato_interno=True).write(
                    {"dependente_vinculo_ids": [(4, d.id) for d in deps]})
                return Contrato
        titular = titular_v.paciente_id
        assinante = self._gz_termo_assinante(tipo, titular_v, deps)
        versao = self._gz_termo_versao_do_assinante(versao, assinante, titular)
        # A EMPRESA DO TERMO É A UNIDADE DO CONVÊNIO (A3, 15/10/2026). O texto
        # imprime a razão social e o CNPJ dela, e o pedido de assinatura e os
        # avisos herdam esta empresa. Era `titular.company_id or env.company`:
        # no site, `env.company` é a empresa do website, e o termo de inclusão
        # de um convênio da MFU nascia na FOR. Mesma regra do pedido do
        # autoatendimento (`gz_clinica_adesao/controllers/main.py:228`).
        # Convênio válido em todas (sem filial): como antes. Termos antigos:
        # a migração 19.0.2.8.0 só registra (decisão 5).
        empresa = (titular_v.sudo().convenio_id.convenio_company_id
                   or titular.company_id or self.env.company)
        return Contrato.create({
            "tipo_id": tipo.id, "versao_id": versao.id,
            "company_id": empresa.id,
            "vinculo_id": titular_v.id,
            "dependente_vinculo_ids": [(6, 0, deps.ids)],
            "res_model": titular_v._name, "res_id": titular_v.id,
            "envio_pendente": True,
            "parte_ids": [(0, 0, {
                "papel": "contratante", "partner_id": assinante.id,
                "nome": assinante.name, "documento": assinante.vat or False,
                "email": assinante.email, "telefone": assinante.phone})],
        })

    def _gz_termo_assinante(self, tipo, titular_v, deps):
        """Quem assina o termo: o TITULAR da família, sempre — salvo a saída do dependente ADULTO
        a pedido próprio (obra 0512, Q49/Q49a; substitui a D4(a) da O2C, que dependia de chave e
        de parecer): o termo de EXCLUSÃO de UMA pessoa, gerado com a marca do servidor
        `gz_saida_assina_dependente` (o balcão, "Sair do convênio (assinado por ele)"), é
        assinado por ELA. A regra da saída (adulto, aviso ao titular, sem gastar troca) é do
        núcleo (`gz_sair_pelo_proprio`), no efeito do termo."""
        exclusao = self.env.ref(TIPO_DO_EVENTO["exclusao"], raise_if_not_found=False)
        if tipo == exclusao and len(deps.paciente_id) == 1 \
                and gz_marca(self.env, "gz_saida_assina_dependente"):
            pessoa = deps.paciente_id.sudo()
            # Q65: quem assina sem CPF não assina — a única prova da saída sairia com "CPF" vazio
            if not cpf_valido(pessoa.vat):
                raise UserError(_(TEXTO_CPF_DO_ASSINANTE) % (
                    primeiro_nome(pessoa.name) or _("O dependente")))
            return deps.paciente_id
        return titular_v.paciente_id

    def _gz_termo_versao_do_assinante(self, versao, assinante, titular):
        """Q54 (correção 1 da obra 0512): quando quem assina NÃO é o titular (a saída a pedido do
        próprio dependente, decidida em `_gz_termo_assinante`), o texto é o de uma linha em nome
        dele (`modelo_termo_exclusao_pelo_proprio`). O termo assinado pelo titular fica com a
        versão de sempre. Sem o modelo (apagado à mão), a versão de sempre."""
        if assinante == titular:
            return versao
        modelo = self.env.ref("gz_contratos_clinica.modelo_termo_exclusao_pelo_proprio",
                              raise_if_not_found=False)
        proprio = modelo.sudo().versao_atual_id if modelo else False
        return proprio if proprio and proprio.modelo_id.tipo_id == versao.modelo_id.tipo_id \
            else versao

    def _gz_termo_automatico(self, evento):
        """O2C / S8: o termo do `evento` sai sozinho (envio automático ligado e modelo escolhido
        nas Configurações)? A frase "o que vai acontecer" só promete o termo que vai nascer."""
        if _parametro(self.env, evento + "_auto", str(PADRAO_AUTOMATICO[evento])) != "True":
            return False
        return self._gz_termo_tem_modelo(evento)

    @gz_despacho
    def _gz_termo_tem_modelo(self, evento):
        """O modelo do termo do `evento` está escolhido nas Configurações, com versão publicada
        (o termo PODE nascer, mesmo com o envio automático desligado — Q53)."""
        modelo = self.env["gz.contrato.modelo"].sudo().browse(int(
            _parametro(self.env, evento + "_modelo_id", "0") or 0)).exists()
        return bool(modelo.versao_atual_id)

    @gz_despacho
    def _gz_termo_garantir(self, evento):
        """Q53 (correção 1 da obra 0512, "Mudar de titular"): o termo do `evento` deste vínculo
        nasce agora, mesmo com o envio automático desligado (`_gz_termo_novo(..., forcar=True)`,
        o mesmo caminho do "Reenviar termo"). O que já nasceu pelos gatilhos de sempre (o
        automático, ou o de adesão da família ainda na fila, que leva a pessoa) vale e não é
        repetido. Devolve o termo (ou vazio)."""
        self.ensure_one()
        Contrato = self.env["gz.contrato"].sudo()
        dominio = [("dependente_vinculo_ids", "in", self.ids),
                   ("efeito", "in", (evento, "adesao"))]
        existente = Contrato.search(dominio, order="id desc", limit=1)
        if existente:
            return existente
        self._gz_termo_novo(evento, forcar=True)
        return Contrato.search(dominio, order="id desc", limit=1)

    def _gz_termo_cancelar_pendentes(self):
        """Termos que perderam o sentido: adesão/inclusão de quem saiu."""
        Contrato = self.env["gz.contrato"].sudo()
        pendentes = Contrato.browse()
        for vinculo in self:
            if vinculo.tipo_titularidade == "titular":
                pendentes |= Contrato.search([("vinculo_id", "=", vinculo.id)])
            else:
                na_fila = Contrato.search([
                    ("dependente_vinculo_ids", "in", vinculo.ids),
                    ("envio_pendente", "=", True), ("estado", "=", "rascunho")])
                na_fila.with_context(gz_contrato_interno=True).write(
                    {"dependente_vinculo_ids": [(3, vinculo.id)]})
                pendentes |= Contrato.search([
                    ("dependente_vinculo_ids", "in", vinculo.ids)]).filtered(
                    lambda c: not c.dependente_vinculo_ids.filtered("ativo"))
        pendentes = pendentes.filtered(lambda c: c.estado in (
            "rascunho", "gerado", "em_assinatura") and c.tipo_id in (
            self.env.ref(TIPO_DO_EVENTO["adesao"]) |
            self.env.ref(TIPO_DO_EVENTO["inclusao"])))
        for contrato in pendentes:
            contrato.envio_pendente = False
            contrato.action_cancelar()

    # ── O2A (C7/BUG-04): o cancelamento encerra os termos cujo efeito ainda está por vir ─────
    #: os tipos de termo que AINDA mudam o contrato quando assinados: adesão, inclusão e aditivo.
    #: Os termos de exclusão e de cancelamento automáticos registram um fato que já aconteceu (o
    #: efeito é só a nota): continuam, para a família assinar a prova. A exclusão e o cancelamento
    #: do balcão, que valem NA assinatura, o `gz_portal_recepcao` encerra.
    _GZ_TIPOS_QUE_AINDA_VALEM = ("adesao", "inclusao", "aditivo")

    @api.private
    def _gz_termos_abertos_da_familia(self):
        """Os termos ainda não assinados (rascunho, gerado, em assinatura) desta família — do
        titular `self` ou de um dependente dele (ativo, pendente ou que já saiu) — cujo efeito
        ainda está por vir."""
        self.ensure_one()
        titular = self.sudo()
        tipos = self.env["gz.contrato.tipo"]
        for evento in self._GZ_TIPOS_QUE_AINDA_VALEM:
            xmlid = TIPO_DO_EVENTO.get(evento) or "gz_contratos_clinica.tipo_termo_%s" % evento
            tipos |= self.env.ref(xmlid, raise_if_not_found=False) or tipos
        if not tipos:
            return self.env["gz.contrato"].sudo()
        familia = titular.search([("titular_id", "=", titular.paciente_id.id),
                                  ("convenio_id", "=", titular.convenio_id.id)])
        return self.env["gz.contrato"].sudo().search([
            ("estado", "in", ("rascunho", "gerado", "em_assinatura")),
            ("tipo_id", "in", tipos.ids),
            "|", ("vinculo_id", "=", titular.id),
            ("dependente_vinculo_ids", "in", familia.ids or [0])])

    @api.private
    def _gz_abertos_da_familia(self):
        frases = super()._gz_abertos_da_familia()
        for termo in self._gz_termos_abertos_da_familia():
            frases.append(_("termo %(n)s (%(t)s, %(e)s)") % {
                "n": termo.name or "", "t": termo.tipo_id.name or "",
                "e": dict(termo._fields["estado"].selection).get(termo.estado, termo.estado)})
        return frases

    @api.private
    def _gz_encerrar_abertos_da_familia(self, motivo, vinculos=None):
        """Cancela os termos de `_gz_termos_abertos_da_familia` (nada se apaga: o termo fica
        "Cancelado", com a nota do motivo). Um termo que não cancela não trava o cancelamento do
        contrato: fica a nota no titular para a equipe cancelar à mão."""
        frases = super()._gz_encerrar_abertos_da_familia(motivo, vinculos=vinculos)
        for termo in self._gz_termos_abertos_da_familia():
            if vinculos is not None and not (termo.dependente_vinculo_ids & vinculos):
                continue        # R2 (E5): só o termo que toca quem mudou de família
            try:
                with self.env.cr.savepoint():
                    termo.envio_pendente = False
                    termo.action_cancelar()
                    termo.message_post(body=_("Encerrado: %s.") % motivo,
                                       subtype_xmlid="mail.mt_note")
                frases.append(_("termo %(n)s (%(t)s) cancelado") % {
                    "n": termo.name or "", "t": termo.tipo_id.name or ""})
            except Exception as erro:  # noqa: BLE001 — o cancelamento do contrato não para aqui
                _logger.info("GZ Termos: termo %s não cancelado no cancelamento do contrato: %s",
                             termo.name, erro)
                frases.append(_("termo %(n)s NÃO cancelado (%(e)s): cancele à mão em Contratos")
                              % {"n": termo.name or "", "e": erro})
        return frases

    # ── ações da janela ⋯ ────────────────────────────────────────────
    def _gz_termo_aberto_para_papel(self):
        """Obra 2811 (F1.2, ENG-B1): o termo deste vínculo que o papel fecha — o vigente, ainda
        não assinado (rascunho, gerado ou em assinatura). Vazio: não há termo aberto."""
        self.ensure_one()
        termo = self.sudo().gz_termo_contrato_id
        if termo and termo.estado in ("rascunho", "gerado", "em_assinatura"):
            return termo
        return self.env["gz.contrato"].sudo()

    def action_gz_registrar_aceite(self):
        """Só o termo em papel: o eletrônico é sempre o termo configurado."""
        acao = super().action_gz_registrar_aceite()
        acao["context"] = dict(acao.get("context") or {},
                               default_metodo="presencial", gz_so_papel=True)
        acao["name"] = _("Registrar termo assinado em papel")
        return acao

    def action_gz_convenio_acoes(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "new",
                "name": _("Convênio de %s") % self.paciente_id.name,
                "views": [(self.env.ref(
                    "gz_contratos_clinica.view_gz_convenio_acoes_form").id,
                    "form")]}

    def action_gz_termo_reenviar(self):
        """Botão "Reenviar termo". Gera, envia ou reenvia em `sudo` (link novo ao titular, que
        derruba o anterior); por isso confere ANTES quem pode alterar o vínculo — a recepção, o
        gestor, o administrador (varredura de RPC da auditoria de 16/10/2026: o `call_kw` não
        confere acesso, e qualquer usuário logado reenviava o termo de qualquer família)."""
        self.ensure_one()
        self.check_access("write")
        # FW1: o clique é envio MANUAL — o link do termo sai também no modo restrito do WhatsApp.
        return self.with_context(gz_wa_manual=True)._gz_termo_reenviar()

    def _gz_termo_reenviar(self):
        self.ensure_one()
        contrato = self.gz_termo_contrato_id
        if contrato and contrato.estado == "em_assinatura":
            # Obra 0811: o link que não serviria agora não sai (o `gz_sign` também não o entrega)
            # — e a recepção não lê "reenviado" à toa.
            bloqueio = contrato.sudo()._gz_termo_bloqueio_envio()
            if bloqueio:
                raise UserError(_("O termo não pôde ser enviado: %s") % bloqueio)
            contrato.sudo().request_id.action_reenviar()
            return self._gz_aviso(_("Termo reenviado ao titular."))
        if contrato and contrato.estado in ("rascunho", "gerado"):
            contrato.sudo()._gz_termo_enviar_agora()
        else:
            contrato = self._gz_termo_novo(self._gz_evento_atual(),
                                           forcar=True)
            if not contrato:
                raise UserError(_("Nenhum termo configurado para este caso. "
                                  "Configurações → Clínica → Termos."))
            contrato._gz_termo_enviar_agora()
        contrato = contrato.sudo()
        if contrato.envio_erro:
            raise UserError(_("O termo não pôde ser enviado: %s")
                            % contrato.envio_erro)
        return self._gz_aviso(_("Termo enviado ao titular."))

    def action_gz_termo_imprimir(self):
        """Botão "Imprimir termo". Ler o PDF que já existe pede só a leitura do vínculo (a mesma
        regra da rota `/gz/termo/<id>/pdf`); CRIAR o termo ou gerar o PDF, que são gravações em
        `sudo`, pedem quem altera o vínculo (varredura de RPC da auditoria de 16/10/2026)."""
        self.ensure_one()
        self.check_access("read")
        contrato = self.gz_termo_contrato_id.sudo()
        if not contrato or contrato.estado == "rascunho":
            self.check_access("write")
        if not contrato:
            contrato = self._gz_termo_novo(self._gz_evento_atual(),
                                           forcar=True).sudo()
            contrato.envio_pendente = False
        if not contrato:
            return self.action_gz_imprimir_termo()
        if contrato.estado == "rascunho":
            contrato.action_gerar_documento()
        return {"type": "ir.actions.act_url", "target": "new",
                "url": "/gz/termo/%s/pdf" % self.id}

    def _gz_aviso(self, texto):
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"message": texto, "type": "success",
                           "next": {"type": "ir.actions.act_window_close"}}}


class GzClinicaAceiteWizardTermos(models.TransientModel):
    """Obra 2811 (F1.2, ENG-B1): o termo em papel registrado pelo backend ("Termo e ações" →
    "Registrar termo em papel") fecha o TERMO eletrônico aberto, pela mesma via do balcão
    (`gz.contrato._gz_assinar_em_papel`: o pedido do gz_sign é cancelado pela origem, o link e os
    lembretes param, o termo fica assinado em papel e o efeito registra o aceite presencial).
    Antes ia direto ao aceite do núcleo e o termo ficava "em assinatura", com o link vivo."""
    _inherit = "gz.clinica.aceite.wizard"

    def action_confirmar(self):
        self.ensure_one()
        if self.metodo != "presencial":
            return super().action_confirmar()
        termo = self.vinculo_id._gz_termo_aberto_para_papel()
        if not termo:
            return super().action_confirmar()
        # as mesmas regras do aceite presencial do núcleo: o papel de quem registra e o vínculo
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_registrar_aceite")
        self.vinculo_id.check_access("write")
        if not self.arquivo:
            raise UserError(_("Anexe o termo assinado."))
        termo._gz_assinar_em_papel(base64.b64decode(self.arquivo),
                                   self.arquivo_nome or "termo_assinado.pdf")
        return {"type": "ir.actions.act_window_close"}

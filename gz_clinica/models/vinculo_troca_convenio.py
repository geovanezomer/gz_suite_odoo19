# -*- coding: utf-8 -*-
"""Troca para OUTRA cooperativa (ou convênio) com continuidade (obra 2011, onda 5, O5B — D1, 6b).

**O que havia (cenário 6b).** O convênio de um vínculo não muda por edição; quem se mudava para a
área de outra cooperativa só tinha "cancelar com multa + adesão nova": multa (fora dos 7 dias),
permanência, prazo de uso do desconto e taxa recomeçando para a família toda, trocas zeradas e os 7
dias da desistência reabertos — a família podia sair sem multa logo depois e escapar da permanência.

**A decisão do dono (D1, aceita em 24/11/2026).** Na MESMA cooperativa a troca de UC continua sendo
o aditivo (`aditivo._gz_aditivo_trocar_uc` — não muda aqui). Para OUTRA cooperativa ou convênio:
contrato novo PELO SERVIDOR, com a multa ISENTA e os prazos HERDADOS — "mudar de casa não pune nem
premia".

**A operação única** (`gz_trocar_convenio`), numa transação, com a trava da família:
1. só o gestor (ou o administrador do sistema) — `env.su` NÃO conta (o balcão roda em `sudo` com o
   usuário da recepção; o preparo "a conferir" do balcão é a onda 4);
2. o titular assinou ANTES o termo de adesão do convênio novo (a autorização de débito na UC nova):
   o documento é obrigatório e vira o ACEITE do vínculo novo (sem aceite não há multa — a fuga);
3. cria, pelo caminho de sistema (`gz_transferencia`: sem evento de adesão/inclusão, sem taxa de
   adesão nem de inclusão, sem a regra de quarentena/trocas da inclusão), o titular e os dependentes
   ATIVOS no convênio novo — com `data_adesao` de cada um (o prazo de uso do desconto), o
   `data_inicio_contrato` da família (a permanência) e o plano VIGENTE do convênio novo;
4. passa as consultas marcadas do convênio antigo para o novo (a família não fica "particular");
5. encerra o contrato antigo por `gz_cancelar_contrato` com a isenção do servidor (`MARCA_ISENCAO`)
   e o motivo "Mudou de cooperativa"; a cascata dos dependentes NÃO gasta troca (`gz_sem_troca`), e
   o que estava aberto na família antiga é encerrado (O2A);
6. a tarefa "avisar a cooperativa antiga" vai aos gestores da unidade do convênio antigo.

**O maior risco de regressão (plano, §6):** uma "adesão fantasma" reabriria trocas, quarentena e os 7
dias da desistência. Por isso o vínculo novo NÃO tem evento de adesão, e o evento `troca_convenio`
(um por pessoa) guarda o ELO com o convênio e o vínculo anteriores:
* trocas: a família é contada também no convênio anterior até a troca
  (`_gz_dominio_convenio_familia`, `_gz_dominio_eventos_familia`);
* quarentena e trocas: o "contrato atual" começa na adesão ORIGINAL (`_gz_inicio_contrato_familia`
  devolve o evento de adesão da família antiga, guardado no elo);
* desistência: a janela dos 7 dias é a do vínculo anterior (`_gz_janela_desistencia`), mesmo com o
  termo novo assinado hoje — e o balcão (`gz_portal_recepcao`, `desistencia.py`) segue o núcleo
  porque `_gz_recebeu_por_transferencia` responde também pela troca de cooperativa.
"""
import base64
import binascii

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA, gz_marca
from .vinculo_contrato import MARCA_ISENCAO
from .vinculo_uc_titular import TEXTO_UC_OCUPADA

#: a cadeia de trocas de convênio não passa disto (defesa contra dado circular)
CADEIA_MAX = 20
#: a marca do servidor durante a troca (o motivo do que se encerra na família antiga)
MARCA_TROCA = "gz_troca_convenio"
TEXTO_SO_GESTOR = ("Trocar de cooperativa ou convênio é do gestor da unidade (ou do "
                   "administrador). A recepção prepara pela Gestão de Contratos e o gestor "
                   "confere e conclui.")
RESUMO_ATIVIDADE = "Avisar a cooperativa antiga: a família mudou de cooperativa"


def _b64_valido(valor):
    if not valor:
        return False
    try:
        return bool(base64.b64decode(valor, validate=False))
    except (binascii.Error, TypeError, ValueError):
        return False


def _moeda(valor):
    """R$ no formato brasileiro (1.234,56)."""
    texto = "%.2f" % (valor or 0.0)
    inteiro, centavos = texto.split(".")
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return "R$ %s,%s" % (".".join(grupos), centavos)


class GzVinculoEventoTrocaConvenio(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    tipo = fields.Selection(
        selection_add=[("troca_convenio", "Troca de cooperativa/convênio")],
        ondelete={"troca_convenio": "cascade"})
    gz_convenio_anterior_id = fields.Many2one(
        "res.partner", "Convênio anterior (troca)", readonly=True, index="btree_not_null",
        ondelete="restrict",
        help="Na troca de cooperativa: de qual convênio a família veio. É o elo que mantém as "
             "trocas, a quarentena e os 7 dias da desistência contando do contrato original.")
    gz_vinculo_anterior_id = fields.Many2one(
        "gz.clinica.paciente.convenio", "Vínculo anterior (troca)", readonly=True,
        index="btree_not_null", ondelete="restrict",
        help="O vínculo desta pessoa no convênio anterior, encerrado na troca.")
    gz_inicio_familia_evento_id = fields.Many2one(
        "gz.clinica.vinculo.evento", "Início do contrato da família (troca)", readonly=True,
        ondelete="restrict",
        help="A adesão ORIGINAL da família (no convênio anterior): o contrato atual conta dela.")


class PacienteConvenioTrocaConvenio(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ------------------------------------------------------------------
    # Quem troca
    # ------------------------------------------------------------------
    @api.model
    def _gz_pode_trocar_convenio(self):
        """O gestor da clínica ou o administrador do sistema — `env.su` NÃO conta."""
        usuario = self.env.user
        return usuario.has_group("gz_clinica.group_gestor") \
            or usuario.has_group("base.group_system")

    @api.model
    def _gz_exigir_gestor_troca_convenio(self):
        if not self._gz_pode_trocar_convenio():
            raise AccessError(_(TEXTO_SO_GESTOR))

    # ------------------------------------------------------------------
    # A conferência (a mesma na prévia e na troca)
    # ------------------------------------------------------------------
    @api.private
    def _gz_conferir_troca_convenio(self, novo_convenio, nova_uc, termo=None, exigir_termo=True):
        """Recusa (`UserError`) o que não pode ser trocado; devolve os dados da troca:
        {"convenio", "uc", "numero", "plano", "dependentes", "alerta"}."""
        self.ensure_one()
        vinculo = self.sudo()
        if vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("A troca de cooperativa parte do titular, com o contrato ativo."))
        novo_convenio = (novo_convenio or self.env["res.partner"]).sudo()
        if not novo_convenio or not novo_convenio.is_convenio:
            raise UserError(_("Escolha a cooperativa (ou o convênio) para onde a família vai."))
        if novo_convenio == vinculo.convenio_id:
            raise UserError(_(
                "A família já está em %s. Na MESMA cooperativa, a troca da conta de luz é um "
                "aditivo: use \"Editar contrato\" (troca da conta de luz).")
                % novo_convenio.display_name)
        hoje = hoje_da_unidade(self.env, self.convenio_id.convenio_company_id or None)   # ARQ-1
        plano = self.env["gz.clinica.plano.comercial"].sudo().gz_vigente(novo_convenio, hoje)
        if not plano:
            raise UserError(_(
                "%s não tem plano comercial vigente. Cadastre o plano antes da troca (a "
                "permanência e a mensalidade da família vêm dele).") % novo_convenio.display_name)
        uc, numero = self._gz_uc_da_troca(novo_convenio, nova_uc)
        if not numero:
            raise UserError(_(
                "Informe a UC (conta de luz) da família em %s — é nela que a cooperativa vai "
                "debitar.") % novo_convenio.display_name if novo_convenio.is_cooperativa else _(
                "Informe o número da carteirinha da família em %s.") % novo_convenio.display_name)
        titular = vinculo.paciente_id
        self._gz_recusar_se_falecido(titular)
        # "um titular por UC" (onda 1, D11): recusa no MESMO convênio (o de destino); em outro
        # convênio, só o alerta — a frase é neutra (nunca diz de quem é a UC)
        if self._gz_uc_ocupantes(novo_convenio, uc.numero or numero, paciente=titular):
            raise UserError(_(TEXTO_UC_OCUPADA))
        alerta = self._gz_uc_alerta_de(novo_convenio, uc.numero or numero, cpf_dono=titular.vat)
        dependentes = vinculo._gz_vinculos_familia(titular, vinculo.convenio_id).sudo()
        for pessoa in titular | dependentes.paciente_id:
            if self.sudo().search_count([("paciente_id", "=", pessoa.id),
                                         ("convenio_id", "=", novo_convenio.id),
                                         ("ativo", "=", True)], limit=1):
                raise UserError(_(
                    "%(p)s já tem vínculo ativo com %(c)s. Resolva esse vínculo antes da troca "
                    "(uma pessoa pertence a uma única família em cada convênio).") % {
                    "p": pessoa.name, "c": novo_convenio.display_name})
        if plano.dependentes_max and len(dependentes) > plano.dependentes_max:
            raise UserError(_(
                "O plano %(plano)s de %(c)s permite até %(max)s dependente(s) por família, e a "
                "família tem %(n)s. Tire quem não vai junto antes da troca.") % {
                "plano": plano.name, "c": novo_convenio.display_name,
                "max": plano.dependentes_max, "n": len(dependentes)})
        if exigir_termo and not _b64_valido(termo):
            raise UserError(_(
                "%(t)s assina ANTES o termo de adesão de %(c)s (a autorização de débito na UC "
                "nova): anexe o termo assinado.") % {
                "t": titular.name, "c": novo_convenio.display_name})
        return {"convenio": novo_convenio, "uc": uc, "numero": uc.numero or numero,
                "plano": plano, "dependentes": dependentes, "alerta": alerta}

    @api.model
    def _gz_uc_da_troca(self, convenio, nova_uc):
        """(UC da lista da cooperativa, número) a partir de um `gz.clinica.uc` ou do texto."""
        UC = self.env["gz.clinica.uc"].sudo()
        if isinstance(nova_uc, models.BaseModel):
            uc = nova_uc.sudo()
            if uc and uc.cooperativa_id != convenio:
                raise UserError(_("A UC %(uc)s é da %(dona)s, não de %(c)s.") % {
                    "uc": uc.numero, "dona": uc.cooperativa_id.display_name,
                    "c": convenio.display_name})
            return uc, uc.numero or ""
        numero = " ".join((nova_uc or "").split()) if isinstance(nova_uc, str) else ""
        if not numero:
            return UC.browse(), ""
        uc = UC.gz_localizar(numero, convenio) if convenio.is_cooperativa else UC.browse()
        return uc, uc.numero or numero

    # ------------------------------------------------------------------
    # O popup: o que vai acontecer (calculado no servidor)
    # ------------------------------------------------------------------
    @api.private
    def gz_troca_convenio_previa(self, novo_convenio, nova_uc=None):
        """"O que vai acontecer", sem gravar nada. {"texto", "frases", "erro"}."""
        self.ensure_one()
        vinculo = self.sudo()
        try:
            dados = self._gz_conferir_troca_convenio(novo_convenio, nova_uc, exigir_termo=False)
        except UserError as erro:
            return {"texto": "", "frases": [], "erro": str(erro.args[0] if erro.args else erro)}
        frases = vinculo._gz_troca_convenio_frases(dados)
        return {"texto": " · ".join(frases), "frases": frases, "erro": ""}

    @api.private
    def _gz_troca_convenio_frases(self, dados):
        """As frases do popup (a ponte dos termos acrescenta as suas)."""
        self.ensure_one()
        vinculo = self.sudo()
        destino = dados["convenio"]
        n = len(dados["dependentes"])
        inicio = vinculo.data_inicio_contrato or vinculo.data_adesao
        mensalidade = (destino.valor_mensalidade or 0.0) + n * (destino.valor_dependente or 0.0)
        frases = [
            _("%(t)s e %(n)s dependente(s) passam de %(de)s para %(para)s") % {
                "t": vinculo.paciente_id.name or "", "n": n,
                "de": vinculo.convenio_id.display_name, "para": destino.display_name},
            _("sem multa"),
            (_("prazos e permanência continuam (desde %s)") % inicio.strftime("%d/%m/%Y"))
            if inicio else _("prazos e permanência continuam"),
            _("nova mensalidade %s") % _moeda(mensalidade),
            _("assina o termo de adesão de %s (débito na UC nova)") % destino.display_name,
            _("avise a cooperativa antiga"),
        ]
        if dados.get("alerta"):
            frases.append(_("atenção: %s") % dados["alerta"])
        abertos = vinculo._gz_abertos_da_familia()
        if abertos:
            frases.append(_("pedidos abertos de %(c)s encerrados: %(n)s") % {
                "c": vinculo.convenio_id.display_name, "n": len(abertos)})
        consultas = vinculo._gz_consultas_da_saida(vinculo | dados["dependentes"])
        if consultas:
            frases.append(_("%(n)s consulta(s) marcada(s) passam para %(c)s") % {
                "n": len(consultas), "c": destino.display_name})
        return frases

    # ------------------------------------------------------------------
    # A troca
    # ------------------------------------------------------------------
    # API em Python (o assistente do gestor; o balcão, na onda 4), não RPC: recebe registros e grava
    # em `sudo` depois de conferir o papel e o acesso — `@api.private`.
    @api.private
    def gz_trocar_convenio(self, novo_convenio, nova_uc=None, termo=None, termo_nome=None,
                           motivo=None):
        """Passa a família (o titular `self` e os dependentes ativos) para `novo_convenio`, com a UC
        `nova_uc` (`gz.clinica.uc` ou o número), sem multa e com os prazos herdados (D1). `termo`:
        o termo de adesão do convênio novo assinado pelo titular (base64) — obrigatório. Devolve o
        vínculo novo do titular."""
        self._gz_exigir_gestor_troca_convenio()
        self.ensure_one()
        self.check_access("write")
        vinculo = self.sudo()
        antigo = vinculo.convenio_id
        titular = vinculo.paciente_id
        destino = (novo_convenio or self.env["res.partner"]).sudo()
        # a trava da família ANTES de ler (a mesma da inclusão, da aprovação e do cancelamento) — o
        # advisory lock é por titular; a segunda chamada grava também a linha dele no destino
        self._gz_travar_familia(titular, antigo)
        if destino:
            self._gz_travar_familia(titular, destino)
        dados = self._gz_conferir_troca_convenio(destino, nova_uc, termo)
        dependentes = dados["dependentes"]
        inicio_original = self._gz_inicio_contrato_familia(titular.id, antigo.id)
        inicio_evento = inicio_original if isinstance(inicio_original, models.BaseModel) \
            else self.env["gz.clinica.vinculo.evento"]
        # 1. o contrato no convênio novo — caminho de SISTEMA (nenhuma adesão fantasma)
        sistema = self.with_context(gz_transferencia=MARCA, **{MARCA_TROCA: MARCA}).sudo()
        comum = {"convenio_id": destino.id, "numero_identificacao": dados["numero"],
                 "uc_id": dados["uc"].id or False, "plano_id": dados["plano"].id}
        novo = sistema.create(dict(comum, **{
            "paciente_id": titular.id, "tipo_titularidade": "titular",
            "data_adesao": vinculo.data_adesao,
            "data_inicio_contrato": vinculo.data_inicio_contrato or vinculo.data_adesao,
            "gz_prazo_desde": vinculo.gz_prazo_desde or False}))
        novos_deps = sistema.browse()
        de_para = {vinculo.id: novo}
        for dep in dependentes:
            novo_dep = sistema.create(dict(comum, **{
                "paciente_id": dep.paciente_id.id, "tipo_titularidade": "dependente",
                "titular_id": titular.id, "data_adesao": dep.data_adesao,
                "gz_prazo_desde": dep.gz_prazo_desde or False}))
            novos_deps |= novo_dep
            de_para[dep.id] = novo_dep
        texto = _("Mudou de cooperativa: de %(de)s para %(para)s%(m)s") % {
            "de": antigo.display_name, "para": destino.display_name,
            "m": (" — %s" % " ".join(motivo.split())) if isinstance(motivo, str)
            and motivo.strip() else ""}
        for anterior_id, vinc_novo in de_para.items():
            vinc_novo._gz_evento("troca_convenio", motivo=texto, titular=titular, extra={
                "gz_convenio_anterior_id": antigo.id, "gz_vinculo_anterior_id": anterior_id,
                "gz_inicio_familia_evento_id": inicio_evento.id or False})
        # 2. o titular assinou ANTES: o termo vira o aceite do vínculo novo (sem aceite, sem multa)
        novo.with_env(self.env).sudo().gz_registrar_aceite(
            "presencial",
            _("Termo de adesão de %(c)s assinado por %(n)s antes da troca de cooperativa "
              "(anexado por %(q)s)") % {"c": destino.display_name, "n": titular.name,
                                        "q": self.env.user.name},
            documento=termo, nome_documento=termo_nome or "termo_adesao_troca.pdf")
        # 3. as consultas marcadas vão junto (antes do cancelamento, que as poria como particular)
        self._gz_troca_mover_consultas(vinculo | dependentes, de_para, destino)
        # 4. o contrato antigo encerra: multa ISENTA pelo servidor, a cascata não gasta troca
        vinculo.with_env(self.env).with_context(**{
            MARCA_ISENCAO: MARCA, "gz_sem_troca": MARCA, MARCA_TROCA: MARCA,
            "gz_troca_convenio_destino": destino.display_name,
        }).sudo().gz_cancelar_contrato(texto, isentar_multa=True)
        # 5. a cooperativa antiga é avisada (manual; J6 ao advogado)
        novo._gz_troca_avisar_cooperativa_antiga(vinculo, dados["numero"])
        return novo.with_env(self.env)

    @api.private
    def _gz_troca_mover_consultas(self, antigos, de_para, destino):
        """As consultas MARCADAS (futuras) da família no convênio antigo passam ao novo, cada uma
        com a carteirinha nova da pessoa."""
        consultas = self.sudo()._gz_consultas_da_saida(antigos.sudo())
        por_pessoa = {self.browse(vid).sudo().paciente_id.id: novo for vid, novo in de_para.items()}
        for consulta in consultas:
            carteirinha = por_pessoa.get(consulta.paciente_id.id)
            if not carteirinha:
                continue
            consulta.write({"convenio_id": destino.id, "gz_carteirinha_id": carteirinha.id})
            consulta.message_post(body=_(
                "A família mudou de cooperativa: a consulta marcada passou para %s.")
                % destino.display_name, subtype_xmlid="mail.mt_note")

    @api.private
    def _gz_troca_avisar_cooperativa_antiga(self, anterior, uc_nova):
        """A tarefa aos gestores da unidade do convênio ANTIGO: parar o débito na UC antiga. A
        autorização nova é o termo de adesão assinado (convênio novo)."""
        self.ensure_one()
        vinculo = self.sudo()
        anterior = anterior.sudo()
        uc_antiga = anterior.uc_id.numero or anterior.numero_identificacao or ""
        empresa = anterior.convenio_id.convenio_company_id or self.env.company
        nota = _("%(t)s e a família mudaram de cooperativa: de %(de)s (UC %(ua)s) para %(para)s "
                 "(UC %(un)s). Avise %(de)s para parar o débito na UC antiga; a autorização de "
                 "débito nova é o termo de adesão de %(para)s, assinado.") % {
            "t": vinculo.paciente_id.name, "de": anterior.convenio_id.display_name,
            "ua": uc_antiga or "-", "para": vinculo.convenio_id.display_name,
            "un": uc_nova or "-"}
        for responsavel in empresa._gz_contato_responsaveis():
            vinculo.paciente_id.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id, note=nota,
                summary=_(RESUMO_ATIVIDADE))
        vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % nota, subtype_xmlid="mail.mt_note")

    @api.private
    def _gz_motivo_contrato_cancelado(self):
        """O motivo do que se encerra na família antiga (O2A): na troca, diz para onde foi."""
        if gz_marca(self.env, MARCA_TROCA):
            return _("a família mudou de cooperativa (para %s)") % (
                self.env.context.get("gz_troca_convenio_destino") or "")
        return super()._gz_motivo_contrato_cancelado()

    def action_gz_trocar_convenio(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window",
                "name": _("Trocar de cooperativa ou convênio"),
                "res_model": "gz.clinica.troca.convenio.wizard",
                "view_mode": "form", "target": "new",
                "context": {"default_vinculo_id": self.id}}

    # ------------------------------------------------------------------
    # O elo: trocas, quarentena e desistência não reabrem
    # ------------------------------------------------------------------
    @api.model
    def _gz_trocas_de_convenio(self, titular, convenio):
        """[(titular_id, convênio anterior, id do evento da troca)] — a cadeia de trocas de
        cooperativa da família de `titular` em `convenio` (e das anteriores)."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        cadeia, vistos, fila = [], set(), [(titular.id, convenio.id, 0)]
        while fila and len(vistos) < CADEIA_MAX:
            pessoa, conv, ate = fila.pop(0)
            if not pessoa or not conv or (pessoa, conv, ate) in vistos:
                continue
            vistos.add((pessoa, conv, ate))
            pessoas = [p for p, _d, _a in self._gz_segmentos_familia(
                self.env["res.partner"].browse(pessoa), self.env["res.partner"].browse(conv))]
            dominio = [("tipo", "=", "troca_convenio"), ("convenio_id", "=", conv),
                       ("titular_id", "in", pessoas or [pessoa]),
                       ("gz_convenio_anterior_id", "!=", False)]
            if ate:
                dominio.append(("id", "<=", ate))
            vistos_ev = set()
            for evento in Evento.search(dominio, order="id"):
                chave = (evento.titular_id.id, evento.gz_convenio_anterior_id.id)
                if chave in vistos_ev:
                    continue
                vistos_ev.add(chave)
                cadeia.append((evento.titular_id.id, evento.gz_convenio_anterior_id, evento.id))
                fila.append((evento.titular_id.id, evento.gz_convenio_anterior_id.id, evento.id))
        return cadeia

    @api.model
    def _gz_dominio_eventos_familia(self, titular, convenio):
        """A família pela linhagem (O2B) + a linhagem no convênio ANTERIOR até a troca."""
        dominio = super()._gz_dominio_eventos_familia(titular, convenio)
        partes = [dominio]
        Partner = self.env["res.partner"]
        for pessoa, anterior, corte in self._gz_trocas_de_convenio(titular, convenio):
            partes.append(super()._gz_dominio_eventos_familia(Partner.browse(pessoa), anterior)
                          & Domain("id", "<=", corte))
        return Domain.OR(partes) if len(partes) > 1 else dominio

    @api.model
    def _gz_dominio_convenio_familia(self, titular, convenio):
        """Trocas: os eventos do convênio anterior contam até a troca."""
        dominio = super()._gz_dominio_convenio_familia(titular, convenio)
        partes = [dominio] + [Domain("convenio_id", "=", anterior.id) & Domain("id", "<=", corte)
                              for _p, anterior, corte in self._gz_trocas_de_convenio(titular,
                                                                                     convenio)]
        return Domain.OR(partes) if len(partes) > 1 else dominio

    @api.model
    def _gz_inicio_contrato_familia(self, titular_id, convenio_id):
        """O vínculo novo da troca não tem adesão própria (de propósito): o contrato atual começa
        na adesão ORIGINAL da família, guardada no elo."""
        inicio = super()._gz_inicio_contrato_familia(titular_id, convenio_id)
        if isinstance(inicio, models.BaseModel) or not titular_id or not convenio_id:
            return inicio
        vinc = self.sudo().search([
            ("paciente_id", "=", titular_id), ("convenio_id", "=", convenio_id),
            ("tipo_titularidade", "=", "titular"), ("ativo", "=", True)], limit=1)
        entrada = vinc._gz_entrou_por_troca_de_convenio() if vinc else False
        return (entrada.gz_inicio_familia_evento_id or inicio) if entrada else inicio

    def _gz_entrou_por_troca_de_convenio(self):
        """O evento da troca de cooperativa pela qual ESTE vínculo nasceu (sem adesão própria
        depois dela), ou vazio."""
        self.ensure_one()
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        entrada = Evento.search([("vinculo_id", "=", self.id), ("tipo", "=", "troca_convenio"),
                                 ("gz_vinculo_anterior_id", "!=", False)],
                                order="id desc", limit=1)
        if entrada and Evento.search_count([("vinculo_id", "=", self.id), ("tipo", "=", "adesao"),
                                            ("id", ">", entrada.id)], limit=1):
            return Evento.browse()
        return entrada

    def _gz_recebeu_por_transferencia(self):
        """O contrato é o da família também na troca de cooperativa: os 7 dias não reabrem. (É por
        este ponto que o balcão — `gz_portal_recepcao`, `desistencia.py` — segue o núcleo.)"""
        recebeu = super()._gz_recebeu_por_transferencia()
        if recebeu or self.tipo_titularidade != "titular":
            return recebeu
        return self.sudo()._gz_entrou_por_troca_de_convenio()

    def _gz_janela_desistencia(self, dia):
        """A janela dos 7 dias de quem trocou de cooperativa é a do vínculo ANTERIOR (a assinatura
        e a adesão originais) — o termo de adesão novo, assinado hoje, não a reabre."""
        self.ensure_one()
        entrada = self.sudo()._gz_entrou_por_troca_de_convenio() \
            if self.tipo_titularidade == "titular" else False
        if entrada and entrada.gz_vinculo_anterior_id:
            return entrada.gz_vinculo_anterior_id._gz_janela_desistencia(dia)
        return super()._gz_janela_desistencia(dia)

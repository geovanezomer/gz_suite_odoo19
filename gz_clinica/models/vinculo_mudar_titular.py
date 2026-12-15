# -*- coding: utf-8 -*-
"""O2C (onda 2 do ciclo do contrato, 24/11/2026): "um titular só" (D10), "Mudar de titular" (P2,
S8) e o dependente que vira titular (D4 a/b/c). Porte do DESENHO e dos TESTES do
`vinculo_mudar_titular.py` do Odoo 20 (C10-SRV6, decisão do dono de 18/11 07:01: "Hoje uma pessoa
não pode ser dependente de mais de 1 titular... A própria recepção deverá poder trocar a
titularidade do dependente"), adaptado à API do 19 (`MARCA`/`gz_marca`, `_gz_evento(sem_troca=)`,
sem `gz_parentesco` no vínculo).

**A regra (D10, a mesma do 20)** mora no vínculo (`paciente_convenio._check_familia_integra` +
`_gz_outro_titular`):
* no MESMO convênio, a pessoa tem UM vínculo ativo (titular OU dependente) — já era assim;
* em TODOS os convênios, a pessoa é dependente ATIVA de UM titular só; ser dependente do MESMO
  titular em dois convênios vale (é a mesma família);
* ser dependente numa família e TITULAR do próprio contrato noutro convênio NÃO é barrado (no 20
  também não: `test_o1211_unidade.py`, "a pessoa é dependente na A e TITULAR do próprio contrato no
  convênio atendido pela B").

**O legado** (`gz_titular_unico_legado`): a migração 19.0.85.7.0 (`end-o2c_titular.py`) marca os
vínculos ativos de dependente das pessoas que JÁ estavam em duas famílias, sem escolher nenhuma; o
gestor recebe a lista ("Dependente de mais de um titular") e uma atividade; a marca sai sozinha
quando a pessoa fica com um titular só. A atualização não quebra (a regra Python não reconfere o
que já está gravado, e entre legados a regra não se barra).

**Mudar de titular** (`gz_mudar_titular`): um ato só — os vínculos ativos da pessoa como
dependente encerram com o evento de exclusão SEM gastar troca da família antiga (`gz_sem_troca`, a
marca do servidor) e o vínculo novo nasce pela inclusão comum na família nova (limite, trocas,
quarentena e a taxa de inclusão do plano de lá; com `gz_contratos_clinica`, os termos de
exclusão/inclusão pelos gatilhos de sempre do vínculo). Se a família nova recusa, nada muda.

**O dependente que vira titular** (`gz_sair_para_ser_titular`, D4):
* (b) a saída não gasta troca da família antiga (`gz_sem_troca`);
* (c) o prazo de uso do desconto não recomeça se o contrato novo nasce até 30 dias após a saída
  (`gz_prazo_desde`, herdado do vínculo de dependente);
* (a) a chave dormente D4a (`res.company.gz_saida_dependente_pelo_proprio`) SAIU na obra 0512 (Q49
  do dono, 05/12/2026): o dependente adulto assina a própria saída pelo `gz_sair_pelo_proprio`
  (`vinculo_titular_adulto.py`), no balcão, sem gestor e sem exigir UC no nome dele.
"""
from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA, gz_marca

#: D4(c): o contrato novo que nasce até N dias depois da saída herda o prazo de uso do desconto
DIAS_PRAZO_HERDADO = 30
#: o resumo da atividade do administrador sobre o legado (também a chave para não duplicar)
RESUMO_ATIVIDADE_TITULAR_LEGADO = "Dependente de mais de um titular: resolver"
TEXTO_TITULAR_LEGADO_SO_SISTEMA = "A marca de dependente de mais de um titular é só do sistema."
#: o que, numa gravação, pode mudar "de quem a pessoa é dependente"
CAMPOS_TITULAR_UNICO = {"ativo", "titular_id", "tipo_titularidade", "paciente_id"}


def _reais(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


class PacienteConvenioTitularUnico(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_titular_unico_legado = fields.Boolean(
        "Dependente de mais de um titular (legado)", readonly=True, copy=False, index=True,
        help="Esta pessoa já era dependente de mais de um titular quando a regra \"um titular "
             "só\" entrou. O sistema não escolhe a família: o gestor resolve (\"Mudar de "
             "titular\" ou tirar de uma das famílias) e a marca sai sozinha quando sobrar um "
             "titular.")
    gz_prazo_desde = fields.Date(
        "Prazo de uso conta desde", readonly=True, copy=False,
        help="D4(c): o contrato novo de quem era dependente e saiu da família até 30 dias antes "
             "herda o prazo de uso do desconto (não recomeça). Vazio: conta da adesão.")

    # ── a marca do legado é só do sistema ─────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not (gz_marca(self.env, "gz_titular_unico_legado") or self.env.is_superuser()):
            if any(vals.get("gz_titular_unico_legado") for vals in vals_list):
                raise UserError(_(TEXTO_TITULAR_LEGADO_SO_SISTEMA))
        registros = super().create(vals_list)
        # D4(c): o titular que nasce herda o prazo de quem saiu da família há pouco. O caminho de
        # sistema (transferência, readesão, troca de plano) não é contrato novo.
        if not self._gz_marca("gz_transferencia"):
            registros.filtered(lambda v: v.tipo_titularidade == "titular")._gz_herdar_prazo()
        return registros

    def write(self, vals):
        if "gz_titular_unico_legado" in vals and not gz_marca(self.env, "gz_titular_unico_legado"):
            raise UserError(_(TEXTO_TITULAR_LEGADO_SO_SISTEMA))
        revisar = self.env["res.partner"]
        if CAMPOS_TITULAR_UNICO & set(vals):
            revisar = self.sudo().filtered("gz_titular_unico_legado").paciente_id
        # quem VOLTA a um vínculo (reinclusão do dependente) recomeça o prazo da data de volta
        # (`_gz_incluir_dependente(reinclusao=True)`): o prazo herdado não vale mais
        voltando = self.browse()
        if vals.get("ativo") and not self._gz_marca("gz_transferencia"):
            voltando = self.sudo().filtered(
                lambda v: not v.ativo and v.tipo_titularidade == "dependente"
                and v.gz_prazo_desde)
        resultado = super().write(vals)
        if voltando:
            voltando.with_context(gz_transferencia=MARCA).write({"gz_prazo_desde": False})
        if revisar:
            self._gz_titular_unico_legado_revisar(revisar)
        return resultado

    # ── o legado ──────────────────────────────────────────────────────
    @api.model
    def _gz_titular_unico_legado_revisar(self, pessoas):
        """Desmarca o legado das pessoas que ficaram com UM titular só (ou nenhum) entre os
        vínculos ativos de dependente: a regra volta a valer para elas."""
        Vinc = self.sudo().with_context(gz_titular_unico_legado=MARCA)
        for pessoa in pessoas:
            marcados = Vinc.search([("paciente_id", "=", pessoa.id),
                                    ("gz_titular_unico_legado", "=", True)])
            if not marcados:
                continue
            titulares = Vinc.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                     ("tipo_titularidade", "=", "dependente")]).titular_id
            if len(titulares) <= 1:
                super(PacienteConvenioTitularUnico, marcados).write(
                    {"gz_titular_unico_legado": False})

    @api.model
    def _gz_titular_unico_legado_marcar(self):
        """Marca TODOS os vínculos ativos de dependente das pessoas que são dependentes ativas de
        mais de um titular (sem escolher nenhum). Devolve os vínculos marcados. Idempotente."""
        self.flush_model(["paciente_id", "titular_id", "ativo", "tipo_titularidade"])
        self.env.cr.execute(SQL(
            """SELECT array_agg(id) FROM %s
                WHERE ativo AND tipo_titularidade = 'dependente' AND titular_id IS NOT NULL
                GROUP BY paciente_id HAVING count(DISTINCT titular_id) > 1""",
            SQL.identifier(self._table)))
        ids = [i for (grupo,) in self.env.cr.fetchall() for i in grupo]
        vinculos = self.sudo().browse(ids)
        if vinculos:
            super(PacienteConvenioTitularUnico, vinculos.with_context(
                gz_titular_unico_legado=MARCA)).write({"gz_titular_unico_legado": True})
        return vinculos

    @api.model
    def _gz_titular_unico_legado_avisar(self):
        """Uma tarefa do gestor por PESSOA em mais de uma família (no cadastro dela), com onde ela
        está. Não duplica: quem já tem a atividade aberta não ganha outra.

        Obra 2811 (F2.1/F2.2, ENG-3/ENG-4): o tipo da caixa "Para o gestor" (`TIPO_GESTOR`) e quem
        recebe pela regra única da unidade (`res.company._gz_contato_responsaveis`, das unidades
        das famílias da pessoa) — antes, "To-Do" fixo ao `base.user_admin`."""
        legados = self.sudo().search([("gz_titular_unico_legado", "=", True),
                                      ("ativo", "=", True)])
        resumo = _(RESUMO_ATIVIDADE_TITULAR_LEGADO)
        Atividade = self.env["mail.activity"].sudo()
        feitas = Atividade.browse()
        for pessoa in legados.paciente_id:
            if Atividade.search_count([("res_model", "=", "res.partner"),
                                       ("res_id", "=", pessoa.id), ("summary", "=", resumo)]):
                continue
            onde = ", ".join("%s (%s)" % (v.titular_id.name, v.convenio_id.name)
                             for v in legados.filtered(lambda v, p=pessoa: v.paciente_id == p))
            nota = Markup("%s<br/>%s") % (
                _("%s é dependente ativo de mais de um titular. Uma pessoa é dependente de um "
                  "titular só: escolha a família (\"Mudar de titular\" no vínculo) ou tire a "
                  "pessoa de uma delas. A lista está em Configurações › Convênios › Dependente de "
                  "mais de um titular.") % pessoa.name,
                escape(onde))
            unidades = legados.filtered(
                lambda v, p=pessoa: v.paciente_id == p).convenio_id.convenio_company_id
            responsaveis = self.env["res.users"]
            for unidade in unidades or self.env.company:
                responsaveis |= unidade._gz_contato_responsaveis()
            for responsavel in responsaveis:
                feitas |= pessoa.sudo().activity_schedule(
                    TIPO_GESTOR, summary=resumo, note=nota, user_id=responsavel.id)
        return feitas

    # ── Mudar de titular (P2 / S8) ────────────────────────────────────
    def _gz_mudar_titular_recusa(self, novo):
        """O motivo de "Mudar de titular" não poder seguir (texto), ou "" — o mesmo para a
        prévia (S8) e para o ato."""
        self.ensure_one()
        antigo, novo = self.sudo(), novo.sudo()
        pessoa = antigo.paciente_id
        if not (antigo.ativo and antigo.tipo_titularidade == "dependente" and antigo.titular_id):
            return _("\"Mudar de titular\" parte do vínculo ativo de um dependente.")
        if not (novo and len(novo) == 1 and novo.ativo and novo.tipo_titularidade == "titular"):
            return _("Escolha o contrato ativo do novo titular.")
        if novo.paciente_id == pessoa:
            return _("%s não pode ser dependente de si mesmo. Para que tenha o próprio contrato, "
                     "use \"Contrato novo\".", pessoa.name)
        if novo.paciente_id == antigo.titular_id:
            return _("%(p)s já é dependente de %(t)s.", p=pessoa.name, t=novo.paciente_id.name)
        # Q60 (correção 1 da obra 0512): sair da família antiga tem a mesma trava de toda saída
        return antigo._gz_recusa_saida()

    @api.private
    def gz_mudar_titular_previa(self, novo):
        """S8: "o que vai acontecer", calculado no servidor, SEM gravar. Devolve
        {"texto": frase, "erro": recusa ou ""}. O balcão (onda 4) chama a mesma."""
        self.ensure_one()
        recusa = self._gz_mudar_titular_recusa(novo)
        if recusa:
            return {"texto": "", "erro": recusa}
        antigo, novo = self.sudo(), novo.sudo()
        pessoa, de, para = antigo.paciente_id.name, antigo.titular_id.name, novo.paciente_id.name
        # a pessoa ainda está na família antiga; na nova, entra 1 (mesma conta da inclusão)
        previa = novo.gz_previa_entrada(saem=0, entram=1)
        if previa["erro"]:
            return {"texto": "", "erro": previa["erro"]}
        partes = [_("%(p)s sai da família de %(a)s (sem gastar troca) e entra na de %(b)s",
                    p=pessoa, a=de, b=para)]
        taxa = novo.plano_id.taxa_inclusao_dependente
        partes.append(_("taxa de inclusão %s", _reais(taxa)) if taxa
                      else _("sem taxa de inclusão"))
        if previa["trocas"]:
            partes.append(_("conta como troca na família de %s", para))
        elif previa.get("a_mais"):
            partes.append(_("a família de %s não tem troca: entra a mais, com a taxa de inclusão",
                            para))
        # Q53 (correção 1 da obra 0512): o termo da família nova nasce SEMPRE que há modelo (mesmo
        # com o envio automático de inclusão desligado) — `_gz_termo_garantir`, no ato
        if self._gz_termo_tem_modelo("inclusao"):
            partes.append(_("%s assina o termo de inclusão", para))
        return {"texto": " · ".join(partes), "erro": ""}

    def _gz_termo_automatico(self, evento):
        """O termo deste evento ("inclusao", "exclusao"...) sai sozinho? Ponto de contribuição: o
        módulo dos termos responde (`gz_contratos_clinica`); sem ele, não há termo."""
        return False

    def _gz_termo_tem_modelo(self, evento):
        """Há modelo de termo para este evento (o termo PODE nascer, mesmo com o envio automático
        desligado)? Ponto de despacho: o módulo dos termos responde; sem ele, não."""
        return False

    def _gz_termo_garantir(self, evento):
        """Q53: o termo deste evento para este vínculo nasce agora, mesmo com o envio automático
        desligado (o que já existe vale). Ponto de despacho: o módulo dos termos o cria; sem ele,
        nenhum. Devolve o termo (ou vazio)."""
        return None

    @api.private
    def gz_mudar_titular(self, novo, motivo=None):
        """Passa o dependente deste vínculo para a família de `novo` (vínculo ATIVO de um TITULAR,
        em qualquer convênio), num ato só. Devolve o vínculo novo. Só a recepção e o gestor; API em
        Python (assistente e balcão), não RPC."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_mudar_titular")
        self.ensure_one()
        self.check_access("write")
        recusa = self._gz_mudar_titular_recusa(novo)
        if recusa:
            raise UserError(recusa)
        antigo, novo = self.sudo(), novo.sudo()
        pessoa = antigo.paciente_id
        # todos os vínculos ATIVOS da pessoa como dependente (o mesmo titular em outro convênio e o
        # legado de dois titulares) encerram juntos: depois do ato, ela é dependente de um só
        saem = self.sudo().search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                   ("tipo_titularidade", "=", "dependente")])
        de = antigo.titular_id
        texto = _("Mudou de titular: de %(de)s para %(para)s (%(c)s), na recepção por %(q)s.",
                  de=de.name, para=novo.paciente_id.name, c=novo.convenio_id.name,
                  q=self.env.user.name)
        if motivo:
            texto = "%s %s" % (texto, " ".join(str(motivo).split())[:300])
        saem.with_context(gz_motivo=texto, gz_sem_troca=MARCA).write({"ativo": False})
        # R2 (E5, decisão do coordenador): o termo de SAÍDA ainda sem assinatura da família antiga
        # que leva esta pessoa perdeu o sentido — encerrado pelo gancho de sempre, só o dela
        # (assinado depois, só registraria: a pessoa já não é daquela família)
        Familia = self.env["gz.clinica.familia"].sudo()
        for velho in saem:
            titular_antigo = Familia._motor_titular_do(velho)
            if titular_antigo:
                titular_antigo._gz_encerrar_abertos_da_familia(
                    _("%(p)s mudou para a família de %(t)s", p=pessoa.name,
                      t=novo.paciente_id.name), vinculos=velho)
        vals = {"paciente_id": pessoa.id, "convenio_id": novo.convenio_id.id,
                "tipo_titularidade": "dependente", "titular_id": novo.paciente_id.id,
                "numero_identificacao": novo.numero_identificacao or False}
        if "uc_id" in self._fields and novo.uc_id:
            vals["uc_id"] = novo.uc_id.id
        entra = self.sudo().create(vals)
        entra._check_familia_integra()
        # Q53 (correção 1 da obra 0512): a mudança vale na hora e o termo de inclusão da família
        # nova (o NOVO titular assina) nasce sempre — não depende do envio automático
        entra._gz_termo_garantir("inclusao")
        # decisão do coordenador (24/11, pela máxima do dono "ninguém fica prejudicado por trocar
        # de família"): o prazo de uso do desconto já cumprido segue com a pessoa — a mesma
        # herança do D4(c), sem recomeçar na família nova
        inicio = antigo.gz_prazo_desde or antigo.data_adesao
        herda = {}
        if inicio and entra.data_adesao and inicio < entra.data_adesao:
            herda["gz_prazo_desde"] = inicio
        # S10 (sabatina do dono, 06/12): mudar de titular HERDA as datas — a permanência própria
        # (a multa do dependente, S2) segue contando de quando a pessoa entrou, sem multa na saída
        permanencia = antigo.gz_permanencia_desde or antigo.data_adesao
        if permanencia and permanencia != entra.data_adesao:
            herda["gz_permanencia_desde"] = permanencia
        if herda:
            entra.with_context(gz_transferencia=MARCA).write(herda)
        nota = Markup("🔁 %s") % texto
        for parceiro in (pessoa | de | novo.paciente_id):
            parceiro.with_context(gz_registro_clinico=True).sudo().message_post(
                body=nota, subtype_xmlid="mail.mt_note")
        return entra

    def action_gz_mudar_titular(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("Mudar de titular"),
                "res_model": "gz.clinica.vinculo.mudar.titular.wizard", "view_mode": "form",
                "target": "new", "context": {"default_vinculo_id": self.id}}

    # ── D4: o dependente que vira titular ─────────────────────────────
    def _gz_empresa_do_vinculo(self):
        """A unidade do vínculo: a regra única `_gz_empresa_da_regra` (obra ARQ F3)."""
        self.ensure_one()
        return self._gz_empresa_da_regra()

    @api.private
    def gz_sair_para_ser_titular(self, motivo=None):
        """D4: o dependente sai da família para ter o PRÓPRIO contrato (recepção ou administrador).
        Desde a correção 1 da obra 0512 (Q56), quem assina o termo de saída é ELE (o mesmo caminho
        do "Sair do convênio (assinado por ele)", Q49): só ADULTO (`_gz_exigir_titular_adulto`) e
        o titular é avisado (`_gz_avisar_titular_da_saida`).

        (b) a saída não gasta troca da família antiga; (c) o contrato novo que nascer até 30 dias
        depois herda o prazo de uso do desconto (`_gz_herdar_prazo`, no contrato novo). O ramo (a)
        (a chave D4a) saiu na obra 0512: a saída assinada pela própria pessoa é
        `gz_sair_pelo_proprio` (Q49)."""
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_sair_para_ser_titular")
        self.check_access("write")
        vinc = self.sudo()
        pessoa, titular = vinc.paciente_id, vinc.titular_id
        if not (vinc.ativo and vinc.tipo_titularidade == "dependente" and titular):
            raise UserError(_("A saída para ter o próprio contrato parte do vínculo ativo de um "
                              "dependente."))
        self._gz_exigir_titular_adulto(pessoa, vinc._gz_empresa_da_regra(),
                                       acao=_("ter o próprio contrato"))
        vinc._gz_exigir_saida_livre()       # Q60: a mesma trava de toda saída
        texto = _("Saiu da família de %(t)s para ter o próprio contrato (não conta como "
                  "troca), por %(q)s.", t=titular.name, q=self.env.user.name)
        if motivo:
            texto = "%s %s" % (texto, " ".join(str(motivo).split())[:300])
        vinc.with_context(gz_motivo=texto, gz_sem_troca=MARCA).write({"ativo": False})
        vinc._gz_avisar_titular_da_saida(para_ser_titular=True)
        for parceiro in pessoa | titular:
            parceiro.with_context(gz_registro_clinico=True).sudo().message_post(
                body=texto, subtype_xmlid="mail.mt_note")
        return vinc

    def _gz_herdar_prazo(self):
        """D4(c): o titular que nasce até 30 dias depois de sair como dependente (de qualquer
        família) herda o prazo de uso do desconto do vínculo de dependente; senão, conta da adesão
        (`gz_prazo_desde` vazio)."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        for vinculo in self.sudo().filtered(lambda v: v.tipo_titularidade == "titular"):
            desde = False
            adesao = vinculo.data_adesao or hoje_da_unidade(self.env)   # ARQ-1
            saida = Evento.search([
                ("paciente_id", "=", vinculo.paciente_id.id),
                ("vinculo_id.tipo_titularidade", "=", "dependente"),
                ("vinculo_id", "!=", vinculo.id),
                ("tipo", "in", ("exclusao", "saida_idade")), ("anulacao_ids", "=", False),
                ("data", ">=", fields.Datetime.to_datetime(
                    adesao - relativedelta(days=DIAS_PRAZO_HERDADO + 1))),
            ], order="data desc, id desc", limit=1)
            if saida:
                dia_saida = hoje_da_unidade(self.env, momento=saida.data)   # ARQ-1: o dia local da saída
                anterior = saida.vinculo_id
                inicio = anterior.gz_prazo_desde or anterior.data_adesao
                if 0 <= (adesao - dia_saida).days <= DIAS_PRAZO_HERDADO and inicio \
                        and inicio < adesao:
                    desde = inicio
            if (vinculo.gz_prazo_desde or False) != desde:
                vinculo.with_context(gz_transferencia=MARCA).write({"gz_prazo_desde": desde})
                if desde:
                    vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
                        body=_("Contrato novo até %(n)s dias depois de sair da família de %(t)s: "
                               "o prazo de uso do desconto continua contando de %(d)s (não "
                               "recomeça).", n=DIAS_PRAZO_HERDADO,
                               t=saida.titular_id.name or "", d=desde.strftime("%d/%m/%Y")),
                        subtype_xmlid="mail.mt_note")

    def _gz_readesao(self):
        super()._gz_readesao()
        # a aprovação do contrato novo (site/balcão) liga a linha aqui: a data de adesão é hoje
        self._gz_herdar_prazo()

    def gz_desconto_liberado_em(self, procedimento):
        """D4(c): com o prazo herdado, a conta parte de `gz_prazo_desde`, não da adesão."""
        self.ensure_one()
        if not self.gz_prazo_desde:
            return super().gz_desconto_liberado_em(procedimento)
        if not (self.plano_id and procedimento):
            return False
        dias = self.plano_id.gz_dias_prazo(procedimento)
        return self.gz_prazo_desde + relativedelta(days=dias) if dias else False

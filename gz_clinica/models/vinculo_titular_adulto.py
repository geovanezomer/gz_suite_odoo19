# -*- coding: utf-8 -*-
"""Obra 0512 (frente NÚCLEO): titular só adulto (Q47) e a saída do dependente adulto pelo próprio
pedido (Q49/Q49a).

**Q47 (dono, 05/12/2026).** Quem VIRA titular — na transferência da família ou por qualquer outro
caminho — é ADULTO: 18 anos ou mais na data da UNIDADE (`gz_base.hoje`), com a data de nascimento no
cadastro (sem ela, recusa). Sem exceção de emancipado. A regra mora aqui, num ponto só
(`_gz_exigir_titular_adulto`), e vale:

* no `create` do vínculo que nasce titular ATIVO ou AGUARDANDO aprovação ("Contrato novo" no
  backend, a lista da aba Convênio, a importação);
* no `write` que faz alguém PASSAR a titular ativo ou aguardando: o titular inativo que é religado
  (a linha que nunca foi contrato, `_gz_readesao`), o aguardando que é aprovado, a troca da pessoa
  de um vínculo titular;
* na transferência (`vinculo_transferencia._gz_conferir_transferencia`, o novo titular) — que grava
  pelo caminho de sistema e por isso confere ANTES. Num falecimento em que nenhum dependente é
  adulto, a recusa aponta "Cancelar por falecimento (sem multa)".

Os vínculos titulares que já existem e não mudam continuam como estão (a regra só olha quem PASSA a
titular). As válvulas de sistema que já existiam continuam valendo — `gz_transferencia` (a
sentinela do servidor, em `sudo`: o pré-cadastro do site/balcão nasce aguardando por ela, a
transferência, a troca de cooperativa e o "Desfazer cancelamento" gravam por ela) e a carga dos dados
de um módulo (`gz_na_carga_do_modulo`). Nenhuma válvula nova; nada que venha do cliente desliga a
regra.

**Q49 (dono, 05/12/2026).** O dependente ADULTO assina a própria saída, no balcão, com a recepção:
sem gestor, sem exigir UC no nome dele, sem multa, sem gastar troca da família (a família não
escolheu); o titular é AVISADO, sem veto. `gz_sair_pelo_proprio` é o ato do núcleo; o termo de
exclusão assinado pela pessoa é de quem chama (o balcão), que não reimplementa a regra. Substitui a
chave dormente D4a (`res.company.gz_saida_dependente_pelo_proprio`, removida nesta obra).
"""
from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from .familia_frases import recusa
from .gz_marcas import MARCA, gz_na_carga_do_modulo

#: Q47: a idade mínima de quem é titular (e de quem assina a própria saída, Q49)
IDADE_ADULTO = 18


class PacienteConvenioTitularAdulto(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ------------------------------------------------------------------
    # Q47: a regra, num ponto só
    # ------------------------------------------------------------------
    @api.model
    def _gz_idade_na_unidade(self, pessoa, empresa):
        """A idade (anos completos) de `pessoa` no dia de hoje da `empresa`, ou None sem a data de
        nascimento."""
        nascimento = pessoa.sudo().data_nascimento
        if not nascimento:
            return None
        hoje = hoje_da_unidade(self.env, empresa or self.env.company)
        return relativedelta(hoje, nascimento).years

    @api.model
    def _gz_e_adulto(self, pessoa, empresa):
        """`pessoa` tem 18 anos ou mais hoje na `empresa` (com a data de nascimento)?"""
        anos = self._gz_idade_na_unidade(pessoa, empresa)
        return anos is not None and anos >= IDADE_ADULTO

    @api.model
    def _gz_recusa_titular_adulto(self, pessoa, empresa, acao=None):
        """Q47: a recusa ({"codigo", "texto"}, `familia_frases`) quando `pessoa` (res.partner) não
        tem data de nascimento (`sem_nascimento`) ou tem menos de 18 anos na data de hoje da
        `empresa` (`menor_de_18`); None quando pode. `acao`: o que só adulto pode (padrão: "ser
        titular de contrato"). O motor de família lê o código; `_gz_exigir_titular_adulto`
        levanta com o texto (obra ARQ F3, REV-11: o texto mora nas frases da família)."""
        pessoa = pessoa.sudo()
        valores = {"p": pessoa.name or _("A pessoa"), "acao": acao or _("ser titular de contrato")}
        anos = self._gz_idade_na_unidade(pessoa, empresa)
        if anos is None:
            return recusa("sem_nascimento", **valores)
        if anos < IDADE_ADULTO:
            return recusa("menor_de_18", a=anos, **valores)
        return None

    @api.model
    def _gz_exigir_titular_adulto(self, pessoa, empresa, acao=None):
        """Q47: `UserError` com o texto pronto quando `pessoa` não pode (`_gz_recusa_titular_adulto`);
        não devolve nada quando pode."""
        motivo = self._gz_recusa_titular_adulto(pessoa, empresa, acao)
        if motivo:
            raise UserError(motivo["texto"])

    def _gz_empresa_da_regra(self, convenio=None):
        """A unidade cuja data vale para a regra: a "Filial que atende" do convênio ou, sem ela, a
        empresa ativa."""
        convenio = (convenio if convenio is not None else self[:1].convenio_id).sudo()
        return convenio.convenio_company_id or self.env.company

    def _gz_valvula_de_sistema(self):
        """As válvulas que JÁ existiam (Q47 respeita, não cria): o caminho de gravação de sistema
        (`gz_transferencia`, a sentinela, em `sudo`) e a carga dos dados de um módulo."""
        return self._gz_marca("gz_transferencia") or gz_na_carga_do_modulo(self.env)

    @api.model_create_multi
    def create(self, vals_list):
        if not self._gz_valvula_de_sistema():
            padrao = self.default_get(["tipo_titularidade", "ativo"])
            Partner = self.env["res.partner"]
            Convenio = self.env["res.partner"]
            for vals in vals_list:
                tipo = vals.get("tipo_titularidade", padrao.get("tipo_titularidade"))
                ativo = vals.get("ativo", padrao.get("ativo"))
                if tipo == "titular" and (ativo or vals.get("aguardando_aprovacao")) \
                        and vals.get("paciente_id"):
                    self._gz_exigir_titular_adulto(
                        Partner.browse(vals["paciente_id"]),
                        self._gz_empresa_da_regra(Convenio.browse(vals.get("convenio_id") or [])))
        return super().create(vals_list)

    def write(self, vals):
        if {"tipo_titularidade", "ativo", "aguardando_aprovacao", "paciente_id"} & set(vals) \
                and not self._gz_valvula_de_sistema():
            for v in self.sudo():
                antes_ativo = v.tipo_titularidade == "titular" and v.ativo
                antes_aguarda = v.tipo_titularidade == "titular" and v.aguardando_aprovacao
                tipo = vals.get("tipo_titularidade", v.tipo_titularidade)
                ativo = vals.get("ativo", v.ativo)
                aguarda = vals.get("aguardando_aprovacao", v.aguardando_aprovacao)
                pessoa = self.env["res.partner"].browse(vals["paciente_id"]) \
                    if vals.get("paciente_id") else v.paciente_id
                if tipo != "titular" or not (ativo or aguarda) or not pessoa:
                    continue
                passa = (ativo and not antes_ativo) \
                    or (aguarda and not (antes_ativo or antes_aguarda)) \
                    or pessoa != v.paciente_id
                if passa:
                    self._gz_exigir_titular_adulto(pessoa, v._gz_empresa_da_regra())
        return super().write(vals)

    # ------------------------------------------------------------------
    # Q49: o dependente adulto assina a própria saída
    # ------------------------------------------------------------------
    @api.private
    def gz_sair_pelo_proprio(self, motivo=None):
        """Q49/Q49a: o dependente ADULTO deste vínculo sai da família a pedido PRÓPRIO.

        A saída é gravada como as outras (o `write` do vínculo: evento `exclusao`, a nota, os
        termos e as consultas de quem perde o convênio), sem gastar troca da família
        (`gz_sem_troca`: a família não escolheu) e sem multa (dependente não tem). Não exige gestor
        nem a UC no nome da pessoa. O titular é AVISADO (mensagem na ficha dele, com e-mail), sem
        veto. O termo de exclusão assinado pela pessoa é de quem chama (o balcão): o termo
        automático do titular não nasce (`gz_termos_desligados`). Papel: recepção ou administrador.
        Devolve o vínculo."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_sair_pelo_proprio")
        self.ensure_one()
        self.check_access("write")
        vinc = self.sudo()
        pessoa, titular = vinc.paciente_id, vinc.titular_id
        if not (vinc.ativo and vinc.tipo_titularidade == "dependente" and titular):
            raise UserError(_("A saída a pedido próprio parte do vínculo ativo de um dependente."))
        self._gz_exigir_titular_adulto(pessoa, vinc._gz_empresa_da_regra(),
                                       acao=_("assinar a própria saída"))
        vinc._gz_exigir_saida_livre()       # Q60: a mesma trava de toda saída
        texto = _("Saiu da família de %(t)s a pedido próprio: assinou a própria saída na clínica "
                  "(não conta como troca), com %(q)s.", t=titular.name,
                  q=self.env.user.name)
        if motivo:
            texto = "%s %s" % (texto, " ".join(str(motivo).split())[:300])
        vinc.with_context(gz_motivo=texto, gz_sem_troca=MARCA,
                          gz_termos_desligados=MARCA).write({"ativo": False})
        vinc._gz_avisar_titular_da_saida()
        for parceiro in pessoa | titular:
            parceiro.with_context(gz_registro_clinico=True).sudo().message_post(
                body=Markup("<p>%s</p>") % texto, subtype_xmlid="mail.mt_note")
        return vinc

    def _gz_avisar_titular_da_saida(self, para_ser_titular=False):
        """Q49 (e, desde a correção 1 da obra 0512, Q56 — o "Virar titular"): a saída que o
        PRÓPRIO dependente assinou é AVISADA ao titular — mensagem na ficha dele, com notificação
        (sem veto: a saída já está feita). A fonte única do aviso; a adesão acrescenta o WhatsApp
        (Q55) por cima deste ponto."""
        self.ensure_one()
        vinc = self.sudo()
        pessoa, titular = vinc.paciente_id, vinc.titular_id
        if not titular:
            return
        if para_ser_titular:
            aviso = _("%(p)s saiu da sua família no convênio %(c)s para ter o próprio contrato. "
                      "A saída foi assinada por %(p)s na clínica; não é preciso fazer nada.",
                      p=pessoa.name, c=vinc.convenio_id.name)
        else:
            aviso = _("%(p)s saiu da sua família no convênio %(c)s a pedido próprio. A saída "
                      "foi assinada por %(p)s na clínica; não é preciso fazer nada.",
                      p=pessoa.name, c=vinc.convenio_id.name)
        titular.with_context(gz_registro_clinico=True).sudo().message_post(
            body=aviso, partner_ids=titular.ids, subtype_xmlid="mail.mt_comment")

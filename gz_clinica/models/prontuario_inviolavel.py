# -*- coding: utf-8 -*-
"""Inviolabilidade do prontuário — o que faltava (23/09/2026).

A decisão do Geovane: nada se apaga, e o chatter É o registro. Para isso
valer, o registro precisa ser inviolável de ponta a ponta. A auditoria de
processo achou três furos, fechados aqui NO MODELO (ACL não alcança o
administrador — mesma lição do `gz.clinica.acesso.log`):

1. **Termo de consentimento assinado era editável e apagável.** Data,
   texto, responsável e o arquivo do termo podiam mudar depois da
   assinatura. Agora, assinado, só mudam o estado (revogar, expirar) e
   as observações — a revogação preserva o histórico, como deve.
2. **O ARQUIVO anexado não era protegido.** O texto das mensagens
   clínicas já era imutável (`mail_message_clinico`); o PDF do laudo ou
   o termo digitalizado, anexados no chatter, podiam ser apagados.
3. **Condições de saúde e vacinas podiam ser apagadas.** São histórico:
   corrige-se pelo status (curada, controlada) ou por observação.

Válvula única: o expurgo legal de retenção, com `gz_expurgo_retencao` no
contexto — o mesmo padrão da auditoria da API. FH1 (20/10/2026, pacote 2010a): a
válvula vale só com a SENTINELA do servidor (`gz_marcas.MARCA`): `True` ou qualquer
valor que o cliente mande por RPC não abre (antes, a recepção apagava o PDF do laudo
anexado no chatter com `gz_expurgo_retencao` no contexto da chamada).
"""
from odoo import _, models
from odoo.exceptions import UserError
from .gz_marcas import gz_marca

from .mail_message_clinico import MODELOS_CLINICOS

#: O que define o termo. Depois de assinado, não muda.
CAMPOS_DO_TERMO = {
    "paciente_id", "consulta_id", "procedimento_id", "descricao",
    "data_assinatura", "valido_ate", "exige_responsavel",
    "responsavel_nome", "responsavel_documento", "responsavel_parentesco",
    "arquivo", "arquivo_nome", "company_id",
}

#: Onde um anexo é prontuário.
MODELOS_COM_ANEXO_CLINICO = set(MODELOS_CLINICOS) | {
    "gz.clinica.consentimento", "gz.clinica.pre.autorizacao",
    "gz.clinica.paciente.doenca", "gz.clinica.paciente.vacina",
}


#: O vínculo do convênio: o anexo solto dele é prova do contrato (C2/ODO-1).
MODELO_VINCULO = "gz.clinica.paciente.convenio"


def _expurgo(env):
    return gz_marca(env, "gz_expurgo_retencao")


class ConsentimentoInviolavel(models.Model):
    _inherit = "gz.clinica.consentimento"

    def write(self, vals):
        if not _expurgo(self.env) and CAMPOS_DO_TERMO & set(vals):
            fechados = self.filtered(lambda c: c.estado != "rascunho")
            if fechados:
                raise UserError(_(
                    "O termo %s já foi %s e não se altera. Para mudar, "
                    "revogue-o e colha um termo novo — os dois ficam no "
                    "histórico do paciente."
                ) % (fechados[0].name, dict(self._fields["estado"].selection)
                     .get(fechados[0].estado, fechados[0].estado).lower()))
        return super().write(vals)

    def unlink(self):
        if not _expurgo(self.env) and self.filtered(
                lambda c: c.estado != "rascunho"):
            raise UserError(_(
                "Termo assinado não se apaga — é prontuário. Revogue-o: a "
                "revogação fica registrada e o termo original, preservado."))
        return super().unlink()


class AnexoClinicoInviolavel(models.Model):
    """O anexo de prontuário não se troca, não muda de registro e não se apaga.

    Prontuário é o anexo de um modelo clínico (`MODELOS_COM_ANEXO_CLINICO`) e, desde a FH3
    (20/10/2026, pacote 2010a — achado H2-B1 da auditoria), também o anexo de uma MENSAGEM
    clínica (`mail.message.gz_clinico`) onde quer que ela esteja: o `message_post` passa o anexo
    para o documento da mensagem, e na ficha do paciente ele fica com `res_model = res.partner` —
    a recepção e o gestor trocavam o conteúdo (`datas`) e apagavam o PDF de uma mensagem clínica
    do médico. Mesmo critério do anexo de prontuário: trocar e apagar só com a válvula do expurgo
    legal (a sentinela). A única diferença: o anexo da mensagem acompanha a mensagem quando o
    SERVIDOR a muda de registro (a mesclagem de contatos, `base.partner.merge`, move em `sudo` o
    `res_id` das mensagens e dos anexos juntos) — mudar de registro fora do servidor é recusado.
    """
    _inherit = "ir.attachment"

    def _gz_clinicos(self):
        # `res_field`: anexo de campo binário (o arquivo do termo, por
        # exemplo) é governado pelo `write` do próprio modelo — que já
        # trava depois de assinado. Tratá-lo aqui impediria até editar
        # um termo em rascunho.
        return self.sudo().filtered(
            lambda a: a.res_model in MODELOS_COM_ANEXO_CLINICO
            and not a.res_field)

    def _gz_da_mensagem_clinica(self):
        """Os anexos de `self` que estão numa mensagem clínica (FH3). Uma busca para o lote."""
        candidatos = self.sudo().filtered(lambda a: a.id and not a.res_field)
        if not candidatos:
            return candidatos
        mensagens = self.env["mail.message"].sudo().search([
            ("attachment_ids", "in", candidatos.ids), ("gz_clinico", "=", True)])
        return candidatos & mensagens.attachment_ids

    def _gz_provas_do_contrato(self):
        """C2/ODO-1 (onda 1, 24/11/2026): o anexo SOLTO (sem `res_field`) de um vínculo de convênio
        é prova do contrato — o termo do aceite anterior preservado por `gz_aceite_reabrir`
        (`aceite_contrato.py`, `_gz_preservar_aceite_documento`). Nenhum outro caminho da suíte
        anexa arquivo solto no vínculo (o modelo não tem chatter). O anexo do CAMPO
        (`aceite_documento`, com `res_field`) segue governado pelo `write` do vínculo."""
        return self.sudo().filtered(
            lambda a: a.res_model == MODELO_VINCULO and not a.res_field)

    def _gz_recusar_prova_do_contrato(self):
        raise UserError(_(
            "Este anexo é prova do contrato do convênio (o termo de um aceite anterior) e não se "
            "substitui, não muda de registro e não se apaga. Anexe outro arquivo, se preciso — "
            "este fica."))

    def write(self, vals):
        if not _expurgo(self.env):
            campos = set(vals)
            if {"datas", "raw", "res_model", "res_id", "res_field"} & campos \
                    and self._gz_provas_do_contrato():
                self._gz_recusar_prova_do_contrato()
            if ({"datas", "raw", "res_model", "res_id"} & campos and self._gz_clinicos()) or (
                    ({"datas", "raw"} & campos
                     or ({"res_model", "res_id"} & campos and not self.env.su))
                    and self._gz_da_mensagem_clinica()):
                raise UserError(_(
                    "Anexo de prontuário não se substitui nem muda de "
                    "registro. Anexe a versão nova — a anterior continua "
                    "no histórico."))
        return super().write(vals)

    def unlink(self):
        if not _expurgo(self.env) and self._gz_provas_do_contrato():
            self._gz_recusar_prova_do_contrato()
        if not _expurgo(self.env) and (
                self._gz_clinicos() or self._gz_da_mensagem_clinica()):
            raise UserError(_(
                "Anexo de prontuário não se apaga (CFM 1.821: guarda de 20 "
                "anos). Se foi anexado por engano, registre isso numa nota "
                "— o anexo fica."))
        return super().unlink()


class HistoricoSaudeInviolavel(models.AbstractModel):
    _name = "gz.clinica.historico.inviolavel"
    _description = "Histórico de saúde que não se apaga"

    def unlink(self):
        if not _expurgo(self.env):
            raise UserError(_(
                "Histórico de saúde não se apaga. Corrija pelo status "
                "(curada, controlada) ou registre a correção nas "
                "observações."))
        return super().unlink()


class PacienteDoencaInviolavel(models.Model):
    _name = "gz.clinica.paciente.doenca"
    _inherit = ["gz.clinica.paciente.doenca", "gz.clinica.historico.inviolavel"]


class PacienteVacinaInviolavel(models.Model):
    _name = "gz.clinica.paciente.vacina"
    _inherit = ["gz.clinica.paciente.vacina", "gz.clinica.historico.inviolavel"]

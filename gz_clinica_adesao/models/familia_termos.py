# -*- coding: utf-8 -*-
"""Obra 0811, item 15 (BUG-05; PRD §5-E e PRD-10): **Contratos desta família**.

Hoje a 2ª via da área entrega só o termo assinado mais recente DO PEDIDO (`sorted(…)[-1:]`). Aqui,
todos os termos da FAMÍLIA, com o nome, o detalhe e o selo já escritos. PRD-10: o selo é o ESTADO —
"Vale" · "Esperando assinatura" · "Não vale mais" (a área acrescenta "Substituído em dd/mm" por
herança: a vigência da correção é dela, `gz_portal_recepcao/models/substituido.py`); o canal ("no
celular", "em papel") vai no detalhe, nunca no selo.

De onde vem a família (BUG-05): todo termo nasce por `_gz_termo_criar(…, titular_v, deps)` com
`vinculo_id` = o vínculo do TITULAR (adesão, inclusão, aditivo, exclusão, saída). Somam-se os termos em
que um dependente da família — também quem já saiu — está em `dependente_vinculo_ids` (a exclusão que o
próprio dependente assina pode nascer com outra parte) e os dos pedidos do titular
(`_gz_termos_todos`: o cadastro que ainda não tem vínculo ativo). Filtra pela FAMÍLIA, nunca por
`company_id` (termos antigos nasceram na empresa errada: nota A3, `gz_contratos_clinica/models/
termos.py:433-440`). Entram os assinados e os que esperam assinatura (E1); o cancelado e o recusado
ficam de fora.
"""
import pytz

from odoo import fields, models

from .adesao import celular_do_cadastro
from .conferencia import ASSINATURA_VENCIDA
from .higiene import primeiro_nome_seguro

#: os estados que a lista mostra (E1: "os termos assinados e os que esperam assinatura")
ESTADOS_DA_FAMILIA = ("assinado", "rascunho", "gerado", "em_assinatura")
ESTADOS_A_ASSINAR = ("rascunho", "gerado", "em_assinatura")
#: E2: o nome de cada termo pelo tipo (o resto: o nome do tipo)
NOME_DO_TIPO = {
    "gz_contratos_clinica.tipo_termo_adesao": "Contrato de adesão",
    "gz_contratos_clinica.tipo_termo_cancelamento": "Cancelamento",
}
COM_PESSOAS = {
    "gz_contratos_clinica.tipo_termo_inclusao": "Inclusão de %s",
    "gz_contratos_clinica.tipo_termo_exclusao": "Exclusão de %s",
}
XMLID_ADITIVO = "gz_contratos_clinica.tipo_termo_aditivo"
#: E5 (V4, PRD-6): o porquê do "Enviar ao associado" desligado sem celular/e-mail confirmado — ao lado do
#: "assinado no celular", "Sem contato comprovado" parecia contradição para quem lê
TEXTO_SEM_CONTATO_COPIA = ("Sem celular ou e-mail confirmado para mandar a cópia: baixe e entregue "
                           "impressa.")


def nomes_juntos(nomes):
    """"Lia", "Lia e Davi", "Lia, Davi e Rui" (os primeiros nomes)."""
    nomes = [n for n in nomes if n]
    if len(nomes) <= 1:
        return "".join(nomes)
    return "%s e %s" % (", ".join(nomes[:-1]), nomes[-1])


class GzContratoFamilia(models.Model):
    _inherit = "gz.contrato"

    def _gz_familia_quando(self, momento, empresa, formato):
        """`momento` (UTC) no dia da UNIDADE que mostra a lista (nunca o fuso do usuário)."""
        if not momento:
            return ""
        return pytz.utc.localize(fields.Datetime.to_datetime(momento)).astimezone(
            empresa._gz_fuso()).strftime(formato)

    def _gz_familia_eh(self, xmlid):
        tipo = self.env.ref(xmlid, raise_if_not_found=False)
        return bool(tipo) and self.sudo().tipo_id == tipo

    def _gz_familia_nome(self):
        """E2: "Contrato de adesão" | "Aditivo: troca de UC" | "Aditivo: dados" | "Inclusão de {nome}"
        | "Exclusão de {nome}" | "Cancelamento"."""
        self.ensure_one()
        termo = self.sudo()
        for xmlid, nome in NOME_DO_TIPO.items():
            if termo._gz_familia_eh(xmlid):
                return nome
        if termo._gz_familia_eh(XMLID_ADITIVO):
            dados = termo.gz_aditivo_dados if isinstance(termo.gz_aditivo_dados, dict) else {}
            return "Aditivo: troca de UC" if dados.get("uc") else "Aditivo: dados"
        for xmlid, molde in COM_PESSOAS.items():
            if termo._gz_familia_eh(xmlid):
                pessoas = nomes_juntos([primeiro_nome_seguro(p.name or "") for p in
                                        termo.dependente_vinculo_ids.paciente_id])
                return molde % pessoas if pessoas else molde.split(" de ")[0]
        return termo.tipo_id.name or "Termo"

    def _gz_familia_vencido(self):
        self.ensure_one()
        termo = self.sudo()
        return termo.estado != "assinado" and termo.request_id.state in ASSINATURA_VENCIDA

    def _gz_familia_detalhe(self, empresa):
        """E2: "assinado em dd/mm/aaaa no celular" | "… em papel" | "esperando assinatura desde
        dd/mm"; o vencido diz que não foi assinado a tempo."""
        self.ensure_one()
        termo = self.sudo()
        if termo.estado == "assinado":
            meio = "em papel" if termo.assinatura_meio == "papel" else "no celular"
            quando = self._gz_familia_quando(termo.data_assinatura, empresa, "%d/%m/%Y")
            return ("assinado em %s %s" % (quando, meio)) if quando else ("assinado %s" % meio)
        if self._gz_familia_vencido():
            return "não foi assinado a tempo (o prazo venceu)"
        desde = termo.request_id.enviado_em or termo.create_date
        return "esperando assinatura desde %s" % self._gz_familia_quando(desde, empresa, "%d/%m")

    def _gz_familia_selo(self, empresa):
        """{"texto", "tom"} — o ESTADO (PRD-10). Vale: assinado e em vigor. Não vale mais: o termo
        que venceu sem assinatura e o assinado de um contrato que já foi encerrado (a exclusão e o
        cancelamento assinados continuam "Vale": são a prova da saída)."""
        self.ensure_one()
        termo = self.sudo()
        if termo.estado == "assinado":
            efeito = termo.tipo_id.efeito
            if efeito not in ("exclusao", "cancelamento") and termo.vinculo_id \
                    and not termo.vinculo_id.ativo \
                    and not termo.vinculo_id.aguardando_aprovacao:
                return {"texto": "Não vale mais", "tom": "neutro"}
            return {"texto": "Vale", "tom": "ok"}
        if self._gz_familia_vencido():
            return {"texto": "Não vale mais", "tom": "neutro"}
        return {"texto": "Esperando assinatura", "tom": "alerta"}

    def _gz_familia_copia(self):
        """E3/E5: a quem vai o "Enviar ao associado" (A5: a QUEM ASSINOU, o contratante do termo)
        e, quando não dá, o porquê na tela ({"pessoa", "bloqueio"}; "" = pode). As mesmas regras
        com que a fila descarta a 2ª via (`_gz_por_que_nao_vale_pessoa`, N2b), lidas antes, para o
        botão já nascer desligado com o motivo."""
        self.ensure_one()
        termo = self.sudo()
        pessoa = termo.parte_ids.filtered(lambda p: p.papel == "contratante")[:1].partner_id
        if termo.estado != "assinado" or not termo._gz_documento_final():
            return {"pessoa": pessoa, "bloqueio": "O termo ainda não tem o documento assinado."}
        if not pessoa or not termo._gz_adesao_e_parte(pessoa):
            return {"pessoa": pessoa,
                    "bloqueio": TEXTO_SEM_CONTATO_COPIA}
        if not pessoa._gz_recebe_mensagens():
            return {"pessoa": pessoa, "bloqueio": "Falecido: baixe e entregue à família."}
        if pessoa._gz_adesao_numero_errado():
            return {"pessoa": pessoa, "bloqueio": "Número marcado como errado: atualize o "
                                                  "contato ou entregue impresso."}
        if not celular_do_cadastro(pessoa.phone or ""):
            return {"pessoa": pessoa,
                    "bloqueio": TEXTO_SEM_CONTATO_COPIA}
        espera = pessoa._gz_contato_espera_dias()
        if espera:
            # SEG-16: na espera de 7 dias depois de uma troca de contato, a cópia é impressa
            return {"pessoa": pessoa, "bloqueio": "Contato atualizado há pouco: até %s, baixe e "
                                                  "entregue impresso." % espera[
                                                      "ultimo_dia"].strftime("%d/%m")}
        return {"pessoa": pessoa, "bloqueio": ""}

    def _gz_familia_ordem(self):
        """A data que ordena a lista (mais recente primeiro)."""
        self.ensure_one()
        termo = self.sudo()
        return termo.data_assinatura or termo.create_date or fields.Datetime.now()


class PacienteConvenioFamiliaTermos(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_avisar_titular_da_saida(self, para_ser_titular=False):
        """Q55 (correção 1 da obra 0512): além do aviso do núcleo (a ficha, com notificação), o
        WhatsApp ao titular pela fila única de mensagens (momento `saida_pelo_proprio`, sem dado
        sensível). Isolado (`_gz_contribuir`): a mensagem que não entra na fila nunca desfaz a
        saída já feita."""
        resultado = super()._gz_avisar_titular_da_saida(para_ser_titular=para_ser_titular)
        self.env["gz.extensivel"]._gz_contribuir(
            [], lambda: [self._gz_whatsapp_saida_ao_titular()],
            descricao="WhatsApp ao titular: o dependente assinou a própria saída (Q55)")
        return resultado

    def _gz_whatsapp_saida_ao_titular(self):
        """O envio (ou vazio): ao celular do CADASTRO do titular, se ele recebe mensagens; um por
        saída (a chave é o vínculo que saiu)."""
        self.ensure_one()
        vinculo = self.sudo()
        titular = vinculo.titular_id
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        if not titular or not celular_do_cadastro(titular.phone or "") \
                or not titular._gz_recebe_mensagens() or titular._gz_adesao_numero_errado():
            return Envio
        return self.env["gz.clinica.adesao"]._gz_avisar(
            "saida_pelo_proprio", chave="saida_pelo_proprio:%s" % vinculo.id, pessoa=titular,
            empresa=vinculo._gz_empresa_da_regra(),
            contexto={"dependente": vinculo.paciente_id.name or ""})

    def _gz_vinculo_titular_da_familia(self):
        """O vínculo do TITULAR desta família: o próprio (titular) ou o do titular do dependente, no
        mesmo convênio (o ativo, se houver; senão o mais novo)."""
        self.ensure_one()
        vinculo = self.sudo()
        if vinculo.tipo_titularidade != "dependente":
            return vinculo
        candidatos = vinculo.search([("paciente_id", "=", vinculo.titular_id.id),
                                     ("convenio_id", "=", vinculo.convenio_id.id),
                                     ("tipo_titularidade", "=", "titular")], order="id desc")
        return candidatos.filtered("ativo")[:1] or candidatos[:1]

    def _gz_dependentes_de_sempre(self):
        """Os vínculos de dependente desta família (titular `self`), também os que já saíram."""
        self.ensure_one()
        titular = self.sudo()
        return titular.search([("titular_id", "=", titular.paciente_id.id),
                               ("convenio_id", "=", titular.convenio_id.id),
                               ("tipo_titularidade", "=", "dependente")])

    def _gz_termos_da_familia(self):
        """Os termos da família (assinados e à espera), do mais recente ao mais antigo. `self`: o
        vínculo de qualquer pessoa da família (o dependente leva à família do titular dele)."""
        self.ensure_one()
        titular = self._gz_vinculo_titular_da_familia()
        Contrato = self.env["gz.contrato"].sudo()
        if not titular:
            return Contrato
        dependentes = titular._gz_dependentes_de_sempre()
        dominio = [("estado", "in", ESTADOS_DA_FAMILIA), "|", ("vinculo_id", "=", titular.id),
                   ("dependente_vinculo_ids", "in", dependentes.ids)]
        termos = Contrato.search(dominio)
        pedidos = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_vinculo_id", "=", titular.id)])
        for pedido in pedidos:
            termos |= pedido._gz_termos_todos().filtered(
                lambda t: t.estado in ESTADOS_DA_FAMILIA)
        return termos.sorted(lambda t: (t._gz_familia_ordem(), t.id), reverse=True)


class GzClinicaAdesaoFamiliaTermos(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_termos_da_familia(self):
        """Os termos da família deste pedido: a do vínculo do titular, quando já existe; senão os do
        próprio pedido (o cadastro novo ainda sem vínculo)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.titular_vinculo_id:
            return registro.titular_vinculo_id._gz_termos_da_familia()
        return registro._gz_termos_todos().filtered(
            lambda t: t.estado in ESTADOS_DA_FAMILIA).sorted(
            lambda t: (t._gz_familia_ordem(), t.id), reverse=True)

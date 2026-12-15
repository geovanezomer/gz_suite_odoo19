# -*- coding: utf-8 -*-
"""Obra 0811 (D-V6; ENG-REL §3.2; O6, CD-8): os relatórios de EXCLUSÃO e de CANCELAMENTO, que a
recepção baixa e envia à cooperativa para ela ajustar ou parar o débito na conta de luz.

**O que entra** (O6/Q-REL-1: o que VALEU no período, pela data da unidade): os eventos
`exclusao`/`cancelamento` do NÚCLEO (`gz.clinica.vinculo.evento`) do convênio da unidade — também a
saída feita pelo gestor direto no Odoo, pela troca de família e pela remessa
(Q-REL-2: entra, com "Informado pela cooperativa") — e o termo do SISTEMA ANTIGO assinado (FR14: o
titular sem cadastro, que não gera evento). Pedido registrado e não concluído (a desistência, o
termo à espera do papel) NÃO entra: ainda pode ser revertido.

**As armadilhas da regra** (conferidas no código do núcleo):
* cascata — cancelar o titular grava o `cancelamento` e, na MESMA transação, um `exclusao` por
  dependente (`create_date` igual, o da transação: `odoo/orm/models.py:4809`): essas exclusões
  contam em "Pessoas no contrato" — a contagem e os NOMES de quem caiu junto, o titular primeiro
  (obra 0512, Q51) — e NÃO aparecem no relatório de exclusão;
* idade máxima — SAIU (obra 0512, Q48: a "idade máxima do dependente" sai do sistema; nunca houve
  evento `saida_idade` na produção). Um `saida_idade` antigo ao lado da exclusão é ignorado: a
  linha sai com o motivo pelas outras regras;
* troca de família — `exclusao` (família antiga) + `inclusao` (a nova) do mesmo vínculo na mesma
  transação: entra na exclusão da família antiga ("Passou para outra família").

**Motivo** (Q-REL-3/CD-8): SÓ rótulos fixos — o texto livre do evento (de quem fez) nunca sai,
porque pode trazer dado sensível e vai a terceiro; o falecimento sai como "Saída da família".
"""
from datetime import timedelta

from odoo import api, models

from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro

from .consultas import cpf_formatado
from .relatorio import LINHAS_MAXIMO

#: o termo que fez a saída foi assinado (no máximo) este tanto ANTES do evento — na área, o efeito
#: roda na própria assinatura, segundos depois
TERMO_ANTES = timedelta(minutes=5)
#: o termo automático do backend (gerado DEPOIS da saída) assinado até este prazo
TERMO_DEPOIS = timedelta(days=60)
XMLID_TERMO = {"exclusao": "gz_contratos_clinica.tipo_termo_exclusao",
               "cancelamento": "gz_contratos_clinica.tipo_termo_cancelamento"}
#: os rótulos fixos (Q-REL-3); os da FR14 e do Editar vêm do termo (também fixos)
MOTIVO_GESTOR = "Registrado pelo gestor"
MOTIVO_OUTRA_FAMILIA = "Passou para outra família"
MOTIVO_DESISTENCIA = "Desistência em 7 dias"
MOTIVO_COOPERATIVA = "Informado pela cooperativa"
#: CD-8 (PRD §7.14): o falecimento nunca aparece no que sai — "Saída da família"
MOTIVO_FAMILIA = "Saída da família"
#: o começo do motivo que a remessa grava (`gz_clinica/models/convenio_remessa.py:685-688`); a
#: marca segura da origem (um campo no evento) é do núcleo (Q-REL-2)
PREFIXO_REMESSA = "Cancelado pela cooperativa"


def pessoas_no_contrato(titulares, dependentes):
    """ "3 pessoas: Jair Cancela, Lia Cancela, Davi Cancela" — a contagem no começo e os nomes de
    quem caiu junto (`nome_seguro`), o titular primeiro e os dependentes na ordem da cascata (obra
    0512, Q51: a cooperativa para o débito de cada um)."""
    pessoas = titulares | dependentes
    nomes = [nome_seguro(p.name or "") for p in (titulares + (dependentes - titulares))]
    nomes = [nome for nome in nomes if nome]
    contagem = "1 pessoa" if len(pessoas) == 1 else "%d pessoas" % len(pessoas)
    return "%s: %s" % (contagem, ", ".join(nomes)) if nomes else contagem


class GzRecepcaoRelatorioSaida(models.AbstractModel):
    _inherit = "gz.recepcao.relatorio"

    # ── as linhas ──────────────────────────────────────────────────────
    @api.model
    def _gz_linhas_saida(self, unidade, convenio, inicio, fim, tipo, com_qr=True):
        return [self._gz_linha_saida(unidade, convenio, grupo, tipo, com_qr=com_qr)
                for grupo in self._gz_grupos_saida(unidade, convenio, inicio, fim, tipo)]

    @api.model
    def _gz_grupos_saida(self, unidade, convenio, inicio, fim, tipo):
        """Uma linha por família e dia (e uma por termo do sistema antigo), da mais antiga para a
        mais nova: {"titular", "dia", "quando", "eventos", "cascata", "irmaos", "antigo"}."""
        Evento = self.env["gz.clinica.vinculo.evento"]
        desde, ate = self._gz_limites_utc(unidade, inicio, fim)
        # EXCEÇÕES (gz_clinica): a saída desfeita pelo administrador (engano) não é saída — a
        # exclusão com `anulacao_ids` (o evento `exclusao_anulada`) fica fora do relatório
        principais = Evento.search([
            ("convenio_id", "=", convenio.id), ("tipo", "=", tipo),
            ("anulacao_ids", "=", False),
            ("data", ">=", desde), ("data", "<", ate)], order="data asc, id asc",
            limit=LINHAS_MAXIMO)
        # os eventos das MESMAS transações (cascata, troca de família)
        instantes = list(set(principais.mapped("create_date")))
        da_transacao = {}
        if instantes:
            for evento in Evento.search([
                    ("convenio_id", "=", convenio.id), ("create_date", "in", instantes),
                    ("tipo", "in", ("cancelamento", "exclusao", "inclusao"))],
                    order="id asc"):
                da_transacao.setdefault(evento.create_date, Evento)
                da_transacao[evento.create_date] |= evento
        grupos, ordem = {}, []
        for evento in principais:
            irmaos = da_transacao.get(evento.create_date, Evento) - evento
            if tipo == "exclusao" and irmaos.filtered(
                    lambda e: e.tipo == "cancelamento" and e.titular_id == evento.titular_id):
                continue        # a cascata do cancelamento: conta na linha do cancelamento
            titular = evento.titular_id or evento.paciente_id
            chave = (titular.id, self._gz_dia_local(unidade, evento.data))
            if chave not in grupos:
                grupos[chave] = {"titular": titular, "dia": chave[1], "quando": evento.data,
                                 "eventos": Evento, "cascata": Evento, "irmaos": Evento,
                                 "antigo": False}
                ordem.append(chave)
            grupo = grupos[chave]
            grupo["eventos"] |= evento
            grupo["irmaos"] |= irmaos.filtered(lambda e: e.vinculo_id == evento.vinculo_id)
            if tipo == "cancelamento":
                grupo["cascata"] |= irmaos.filtered(
                    lambda e: e.tipo == "exclusao" and e.titular_id == evento.titular_id
                    and not e.anulacao_ids)
        linhas = [grupos[chave] for chave in ordem]
        for termo in self._gz_termos_antigos(unidade, convenio, desde, ate, tipo):
            linhas.append({"titular": False,
                           "dia": self._gz_dia_local(unidade, termo.data_assinatura),
                           "quando": termo.data_assinatura, "eventos": Evento, "cascata": Evento,
                           "irmaos": Evento, "antigo": termo})
        return sorted(linhas, key=lambda grupo: grupo["quando"])[:LINHAS_MAXIMO]

    @api.model
    def _gz_termos_antigos(self, unidade, convenio, desde, ate, tipo):
        """Os termos do SISTEMA ANTIGO (FR14: sem cadastro, sem evento) assinados no período,
        desta unidade e deste convênio."""
        termos = self.env["gz.contrato"].sudo().search([
            ("company_id", "=", unidade.id), ("gz_rc_saida", "=", tipo),
            ("vinculo_id", "=", False), ("estado", "=", "assinado"),
            ("data_assinatura", ">=", desde), ("data_assinatura", "<", ate)],
            order="data_assinatura asc, id asc", limit=LINHAS_MAXIMO)
        convenios = self.env["gz.recepcao.consulta"]._gz_convenios(unidade)
        return termos.filtered(lambda termo: termo.gz_rc_saida_antigo and self._gz_antigo_do_convenio(
            termo, convenio, convenios))

    @api.model
    def _gz_antigo_do_convenio(self, termo, convenio, convenios):
        """O termo do sistema antigo é deste convênio? Pelo `convenio_id` gravado no termo (quando
        houver); senão, a unidade de UM convênio é a dele; com mais de um, pelo nome que o termo
        guardou (ENG-REL-5c)."""
        dados = termo.gz_rc_saida_antigo or {}
        if dados.get("convenio_id"):
            return dados["convenio_id"] == convenio.id
        if len(convenios) <= 1:
            return True
        return (dados.get("convenio") or "") == (convenio.name or "")

    @api.model
    def _gz_linha_saida(self, unidade, convenio, grupo, tipo, com_qr=True):
        """{"data", "tipo", "titular", "cpf", "cpf_inteiro", "uc", "c5", "c6", "cidade", "qr",
        "tem_qr", "termo", "papel", "termo_id", "eventos", "avisar_termo_id", "enviado"}.
        Exclusão: c5 = quem saiu, c6 = o motivo. Cancelamento: c5 = "N pessoas: <nomes>" (o
        titular primeiro, depois os dependentes da cascata — obra 0512, Q51; no antigo, o texto do
        termo), c6 = o motivo."""
        if grupo["antigo"]:
            return self._gz_linha_antiga(unidade, grupo, tipo, com_qr)
        titular = grupo["titular"]
        # no cancelamento, o vínculo É o do evento (o titular pode ter outro vínculo no convênio, com
        # outra UC: a cooperativa para o débito pela UC); na exclusão, o do titular da família
        vinculo = (grupo["eventos"][:1].vinculo_id if tipo == "cancelamento" else False) \
            or self._gz_vinculo_titular(convenio, titular)
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        if tipo == "exclusao":
            c5 = ", ".join(dict.fromkeys(nome_seguro(e.paciente_id.name or "")
                                         for e in grupo["eventos"]))
            dependentes = Vinculo.concat(*[e.vinculo_id for e in grupo["eventos"]])
        else:
            c5 = pessoas_no_contrato(grupo["eventos"].paciente_id, grupo["cascata"].paciente_id)
            dependentes = Vinculo.concat(*[e.vinculo_id for e in grupo["cascata"]])
        termo = self._gz_termo_saida(tipo, vinculo, dependentes, grupo["quando"])
        motivos = [self._gz_motivo_saida(tipo, evento, vinculo, termo,
                                         grupo["irmaos"].filtered(
                                             lambda e, ev=evento: e.vinculo_id == ev.vinculo_id))
                   for evento in grupo["eventos"]]
        eventos = grupo["eventos"] | grupo["cascata"]
        cpf = cpf_formatado(titular.vat) or "—"
        return dict(self._gz_comprovante(termo, com_qr), **{
            "data": grupo["dia"].strftime("%d/%m/%Y"),
            "tipo": "",
            "titular": nome_seguro(titular.name or ""),
            # O10 (dono, 08/11 22:19): inteiro também no PDF e no pacote
            "cpf": cpf, "cpf_inteiro": cpf,
            "uc": self._gz_uc(vinculo),
            "c5": c5 or "—",
            "c6": "; ".join(dict.fromkeys(motivos)) or MOTIVO_GESTOR,
            "cidade": self._gz_cidade(titular),
            "eventos": eventos.ids,
            # Q-REL-8: o "Sim, enviei" marca o lembrete "avise a cooperativa" do termo da FR14
            "avisar_termo_id": termo.id if termo and termo.sudo().gz_rc_saida else False,
            "enviado": self._gz_selo_enviado(unidade, eventos),
        })

    @api.model
    def _gz_linha_antiga(self, unidade, grupo, tipo, com_qr):
        termo = grupo["antigo"]
        dados = termo.sudo().gz_rc_saida_antigo or {}
        cpf = cpf_formatado(dados.get("titular_cpf") or "") or "—"
        return dict(self._gz_comprovante(termo, com_qr), **{
            "data": grupo["dia"].strftime("%d/%m/%Y"),
            "tipo": "Sistema antigo",
            "titular": nome_seguro(dados.get("titular_nome") or ""),
            "cpf": cpf, "cpf_inteiro": cpf,
            "uc": dados.get("uc") or "—",
            # "todo o grupo familiar" no cancelamento sem nomes (o texto do termo)
            "c5": nome_seguro(dados.get("pessoas") or "") or "—",
            "c6": self._gz_motivo_do_termo(termo, tipo) or MOTIVO_GESTOR,
            "cidade": "—",
            "eventos": [],
            "avisar_termo_id": termo.id,
            "enviado": self._gz_selo_enviado(unidade, self.env["gz.clinica.vinculo.evento"],
                                             termos=termo),
        })

    # ── o termo e o motivo ─────────────────────────────────────────────
    @api.model
    def _gz_termo_saida(self, tipo, vinculo, dependentes, quando):
        """O termo ASSINADO do tipo que fez (ou registrou) a saída: o do vínculo do titular (na
        exclusão, com aqueles dependentes), assinado de 5 min antes do evento (o da área: a saída
        vem da assinatura) até 60 dias depois (o automático do backend, gerado depois) — o mais
        antigo dessa janela. Nenhum: vazio (o pacote põe a linha no LEIA-ME)."""
        Contrato = self.env["gz.contrato"]
        tipo_termo = self.env.ref(XMLID_TERMO[tipo], raise_if_not_found=False)
        if not vinculo or not tipo_termo or (tipo == "exclusao" and not dependentes):
            return Contrato
        dominio = [("vinculo_id", "=", vinculo.id), ("tipo_id", "=", tipo_termo.id),
                   ("estado", "=", "assinado"), ("data_assinatura", ">=", quando - TERMO_ANTES),
                   ("data_assinatura", "<=", quando + TERMO_DEPOIS)]
        if tipo == "exclusao":
            dominio.append(("dependente_vinculo_ids", "in", dependentes.ids))
        return Contrato.search(dominio, order="data_assinatura asc, id asc", limit=1)

    @api.model
    def _gz_motivo_do_termo(self, termo, tipo):
        """O rótulo do termo da área (FR14: a lista fixa; Editar: os rótulos do "sai do contrato"),
        com "Desistência em 7 dias" à frente do cancelamento sem multa nos 7 dias."""
        termo = termo.sudo()
        if termo.gz_rc_saida and termo.gz_rc_saida_motivo:
            if tipo == "cancelamento" and termo.gz_rc_saida_isenta:
                return "%s · %s" % (MOTIVO_DESISTENCIA, termo.gz_rc_saida_motivo)
            return termo.gz_rc_saida_motivo
        return termo.gz_rc_exclusao_motivo or ""

    @api.model
    def _gz_motivo_saida(self, tipo, evento, vinculo, termo, irmaos):
        """O motivo de UMA saída, só com rótulo fixo (Q-REL-3), nesta ordem: falecimento; o termo
        da área; a troca de família; a desistência nos 7 dias; a remessa; o gestor. (A idade
        máxima saiu: obra 0512, Q48.)"""
        if tipo == "exclusao" and evento.paciente_id.falecido:
            return MOTIVO_FAMILIA
        if termo and (tipo == "cancelamento"
                      or evento.vinculo_id in termo.sudo().dependente_vinculo_ids):
            rotulo = self._gz_motivo_do_termo(termo, tipo)
            if rotulo:
                return rotulo
        if irmaos.filtered(lambda e: e.tipo == "inclusao" and e.titular_id != evento.titular_id):
            return MOTIVO_OUTRA_FAMILIA
        if tipo == "cancelamento" and vinculo and self.env["gz.recepcao.desistencia"].search_count([
                ("vinculo_id", "=", vinculo.id), ("dentro_7_dias", "=", True),
                ("data_pedido", "<=", evento.data), ("retencao_resultado", "=", False)], limit=1):
            return MOTIVO_DESISTENCIA
        if (evento.motivo or "").startswith(PREFIXO_REMESSA):
            return MOTIVO_COOPERATIVA
        return MOTIVO_GESTOR

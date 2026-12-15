# -*- coding: utf-8 -*-
"""Os Relatórios de contratos (F10, A11, D-R1; obra 0811, D-V6): o documento que a recepção envia à
cooperativa — de INCLUSÃO (autoriza o débito do dependente na conta de luz), de EXCLUSÃO (o
dependente que saiu) e de CANCELAMENTO (o contrato que acabou). As linhas de saída estão em
`relatorio_saida.py`; o "baixou × enviou" (item 2), em `exportacao.py`.

* **Sempre de um convênio só, o da unidade** (FR5, dono 23/10): cada unidade tem UM convênio
  ("Unidade que atende" = ela, `_gz_convenios`), e o relatório usa esse sem perguntar (o selo
  "<convênio> · o da unidade <unidade>", D-V6). Unidade sem convênio: a mensagem "fale com o
  gestor". Mais de um (não acontece hoje): a escolha aparece só nesse caso, sem "Todos" (Q-REL-9).
* **Inclusão: só o que tem dependente** (FR5, dono 23/10; Q-REL-5 mantida): entra a adesão
  (contrato novo) com 1+ dependente e a inclusão de dependente; o contrato novo só do titular fica
  fora.
* **Período** (A11; Q-REL-4/CD-8: janelas MÓVEIS): dia anterior, últimos 7, últimos 15
  ("Quinzena"), últimos 30 ("Mês") ou um intervalo com calendário (até 366 dias, nunca depois de
  hoje) — sempre pela data da UNIDADE; a tela mostra as datas.
* **Fonte = os eventos do vínculo** (`gz.clinica.vinculo.evento`, D-R1): entra também o que foi
  feito direto no Odoo. Uma linha por família e dia.
* **Colunas**: Data, Titular, CPF, UC, as duas do tipo (`col5`/`col6`: Dependente(s) e Relação;
  Quem saiu e Motivo; Pessoas no contrato e Motivo), Cidade e o QR Code do comprovante da
  assinatura — a URL de verificação do `gz_sign` do termo da linha, com o QR gerado AQUI no servidor
  e embutido no PDF como SVG (o codificador de QR do reportlab, `qrencoder`, o mesmo do comprovante
  do gz_sign; nunca a rota pública `/report/barcode`, que põe a URL no log do nginx e manda
  `Cache-Control: public` — D-R5). Na TELA (V5, dono 10/11: "o QR não é enfeite"), o QR de verdade,
  pequeno, dentro do link que abre a verificação em nova aba (`url`; o SVG é montado pela rota da tela
  só para as primeiras `QR_TELA_MAXIMO` linhas). Sem termo digital: "Assinado em papel".
* **Nada mascarado** (D-V8 na tela; O10, dono 08/11 22:19, no PDF e no pacote: "não podem ir
  mascarados ... Usa-se o CPF e a UC para liberação do cadastro na cooperativa através do
  relatório"): CPF e UC inteiros nos três relatórios, na tela, no PDF e no pacote.
* **Sem quadro de totais** (dono, 21/10 23:11) — nem na tela nem no PDF.
"""
import base64
import re
import tempfile
import unicodedata
import zipfile
from datetime import date, datetime, time, timedelta

import pytz

from odoo import api, models

from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro

from .consultas import cpf_formatado

PERIODOS = (("ontem", "Dia anterior"), ("7", "7 dias"), ("15", "Quinzena"), ("30", "Mês"),
            ("intervalo", "Intervalo"))
#: obra 0811 (D-V6): os três relatórios — o parâmetro na URL é `relatorio` (CD-V4)
TIPOS_RELATORIO = (("inclusao", "Inclusão"), ("exclusao", "Exclusão"),
                   ("cancelamento", "Cancelamento"))
#: o que muda por tipo (os textos do mockup aprovado, `Main.dc.html:1042-1044`; PRD §5-I4)
TIPO_TEXTOS = {
    "inclusao": {
        "titulo": "Relatório de inclusão",
        "sub": "Quem entrou no convênio, para a cooperativa autorizar o débito. Sai sempre do "
               "convênio da unidade que atende.",
        "col5": "Dependente(s)", "col6": "Relação", "um": "inclusão", "varios": "inclusões",
        "vazio": "Nenhuma inclusão no período."},
    "exclusao": {
        "titulo": "Relatório de exclusão",
        "sub": "Dependentes que saíram, para a cooperativa ajustar o débito. Sai sempre do "
               "convênio da unidade que atende.",
        "col5": "Quem saiu", "col6": "Motivo", "um": "exclusão", "varios": "exclusões",
        "vazio": "Nenhuma exclusão no período."},
    "cancelamento": {
        "titulo": "Relatório de cancelamento",
        "sub": "Contratos encerrados, para a cooperativa parar o débito. Sai sempre do convênio da "
               "unidade que atende.",
        "col5": "Pessoas no contrato", "col6": "Motivo", "um": "cancelamento",
        "varios": "cancelamentos", "vazio": "Nenhum cancelamento no período."},
}
INTERVALO_MAXIMO_DIAS = 366
LINHAS_MAXIMO = 2000
QR_PIXELS = 150
#: FR6: o pacote para o convênio (relatório + os termos assinados) — teto de contratos e de bytes
PACOTE_CONTRATOS_MAXIMO = 200
PACOTE_BYTES_MAXIMO = 150 * 1024 * 1024
#: o ZIP vai para um arquivo temporário depois deste tamanho em memória
PACOTE_MEMORIA = 16 * 1024 * 1024
PACOTE_SEM_LINHAS = "%s Não há pacote para baixar: escolha outro período."
PACOTE_GRANDE = ("O pacote passa de %d contratos. Escolha um período menor (ou baixe em duas "
                 "partes).")


def tipo_relatorio(valor):
    """O tipo pedido, ou a inclusão (o tipo forjado ou vazio não vira erro; FR5: o antigo
    `tipo=cadastro` não filtra nada)."""
    return valor if valor in dict(TIPOS_RELATORIO) else "inclusao"


def contagem(tipo, n):
    """ "1 inclusão", "3 exclusões", "nenhum cancelamento" não: "0 cancelamentos"."""
    textos = TIPO_TEXTOS[tipo]
    return "%d %s" % (n, textos["um"] if n == 1 else textos["varios"])


def periodo_curto(inicio, fim):
    """ "02/11 a 08/11" (ou "07/11" quando é um dia só)."""
    if not inicio or not fim:
        return ""
    if inicio == fim:
        return inicio.strftime("%d/%m")
    return "%s a %s" % (inicio.strftime("%d/%m"), fim.strftime("%d/%m"))


def nome_de_arquivo(texto, limite=60):
    """O texto como pedaço de nome de arquivo: sem acento, só letras, números e "-", o resto vira
    "_" ("TADES/2026/0019" → "TADES-2026-0019"; "Thamys Lima da Rosa" → "Thamys_Lima_da_Rosa")."""
    texto = unicodedata.normalize("NFKD", (texto or "").replace("/", "-")).encode(
        "ascii", "ignore").decode()
    texto = re.sub(r"[^A-Za-z0-9-]+", "_", texto).strip("_-")
    return texto[:limite].strip("_-") or "sem_nome"


def qr_svg(valor):
    """O QR Code de `valor` em SVG (um caminho só, módulos pretos sobre branco, 4 de margem)."""
    from reportlab.graphics.barcode import qrencoder
    codigo = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    codigo.addData(valor)
    codigo.make()
    lado = codigo.getModuleCount()
    caminho = "".join("M%d %dh1v1h-1z" % (coluna + 4, linha + 4)
                      for linha in range(lado) for coluna in range(lado)
                      if codigo.isDark(linha, coluna))
    total = lado + 8
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
            'shape-rendering="crispEdges"><rect width="%d" height="%d" fill="#fff"/>'
            '<path fill="#000" d="%s"/></svg>' % (total, total, QR_PIXELS, QR_PIXELS, total, total,
                                                   caminho)).encode()


class GzRecepcaoRelatorio(models.AbstractModel):
    _name = "gz.recepcao.relatorio"
    _description = "Gestão de Contratos: os relatórios de contratos (só pelo servidor)"

    # ── os filtros ─────────────────────────────────────────────────────
    @api.model
    def _gz_periodo(self, unidade, periodo, de=None, ate=None):
        """(primeiro dia, último dia, erro) no calendário da unidade."""
        hoje = unidade._gz_hoje()
        if periodo == "ontem":
            return hoje - timedelta(days=1), hoje - timedelta(days=1), ""
        if periodo in ("7", "15", "30"):
            return hoje - timedelta(days=int(periodo) - 1), hoje, ""
        if periodo == "intervalo":
            try:
                inicio = date.fromisoformat(de or "")
                fim = date.fromisoformat(ate or "")
            except (TypeError, ValueError):
                return None, None, "Escolha as duas datas do intervalo."
            if inicio > fim:
                return None, None, "A data \"De\" vem antes da data \"Até\"."
            if fim > hoje:
                return None, None, "O intervalo não pode passar de hoje."
            if (fim - inicio).days >= INTERVALO_MAXIMO_DIAS:
                return None, None, "Escolha um intervalo de até 366 dias."
            return inicio, fim, ""
        return None, None, "Escolha o período."

    @api.model
    def _gz_convenio(self, unidade, convenio_id=0):
        """(convênio, convênios da unidade): com UM convênio na unidade, é ele (o parâmetro não
        importa); com mais de um, o escolhido entre eles (ou nenhum); com zero, nenhum."""
        convenios = self.env["gz.recepcao.consulta"]._gz_convenios(unidade)
        if len(convenios) == 1:
            return convenios, convenios
        return convenios.filtered(lambda convenio: convenio.id == convenio_id), convenios

    @api.model
    def _gz_limites_utc(self, unidade, inicio, fim):
        """(desde, até) em UTC sem fuso: do começo de `inicio` ao começo do dia depois de `fim`,
        no calendário da unidade."""
        fuso = unidade._gz_fuso()

        def utc(dia):
            return fuso.localize(datetime.combine(dia, time.min)).astimezone(
                pytz.utc).replace(tzinfo=None)

        return utc(inicio), utc(fim + timedelta(days=1))

    @api.model
    def _gz_dia_local(self, unidade, momento):
        return pytz.utc.localize(momento).astimezone(unidade._gz_fuso()).date()

    # ── as linhas ──────────────────────────────────────────────────────
    @api.model
    def _gz_linhas(self, unidade, convenio, inicio, fim, tipo="inclusao", com_qr=True):
        """As linhas do relatório `tipo`, da mais antiga para a mais nova. Cada linha leva os
        eventos dela ("eventos", para a marca de enviado do "Sim, enviei") e o selo "já constou em
        relatório enviado em dd/mm" (só de envio confirmado, Q-REL-7). Inclusão: só as que têm
        dependente (FR5). `com_qr`: o SVG do QR (o PDF); a tela só mostra o selo."""
        tipo = tipo_relatorio(tipo)
        if tipo != "inclusao":
            return self._gz_linhas_saida(unidade, convenio, inicio, fim, tipo, com_qr=com_qr)
        linhas = []
        for grupo in self._gz_grupos(unidade, convenio, inicio, fim):
            linha = self._gz_linha(convenio, grupo, com_qr=com_qr)
            eventos = self.env["gz.clinica.vinculo.evento"].concat(*grupo["eventos"])
            linha["eventos"] = eventos.ids
            linha["avisar_termo_id"] = False
            linha["enviado"] = self._gz_selo_enviado(unidade, eventos)
            linhas.append((grupo["quando"], linha))
        # Q8 (dono, 12/11 07:51): a troca de titular também vai à cooperativa no de inclusão
        for quando, eventos in self._gz_trocas_de_titular(unidade, convenio, inicio, fim):
            linha = self._gz_linha_troca(unidade, convenio, eventos, com_qr=com_qr)
            linha["eventos"] = eventos.ids
            linha["avisar_termo_id"] = False
            linha["enviado"] = self._gz_selo_enviado(unidade, eventos)
            linhas.append((quando, linha))
        return [linha for _quando, linha in sorted(linhas, key=lambda par: par[0])]

    # ── Q8: a troca de titular no relatório de inclusão ─────────────────
    @api.model
    def _gz_trocas_de_titular(self, unidade, convenio, inicio, fim):
        """[(quando, eventos)] — uma por troca (família e dia). Os eventos `transferencia` que
        `gz_transferir_titularidade` grava (um por pessoa da família, todos com o NOVO titular em
        `titular_id`), na ordem em que nasceram: o do novo titular, os dos irmãos e, por último,
        o do titular ANTIGO."""
        desde, ate = self._gz_limites_utc(unidade, inicio, fim)
        eventos = self.env["gz.clinica.vinculo.evento"].search([
            ("convenio_id", "=", convenio.id), ("tipo", "=", "transferencia"),
            ("data", ">=", desde), ("data", "<", ate)],
            order="data asc, id asc", limit=LINHAS_MAXIMO)
        grupos, ordem = {}, []
        for evento in eventos:
            chave = (evento.titular_id.id, self._gz_dia_local(unidade, evento.data))
            if chave not in grupos:
                grupos[chave] = evento
                ordem.append(chave)
            else:
                grupos[chave] |= evento
        return [(grupos[chave][:1].data, grupos[chave]) for chave in ordem]

    @api.model
    def _gz_linha_troca(self, unidade, convenio, eventos, com_qr=True):
        """A linha "Troca de titular": o NOVO titular (o CPF que a cooperativa passa a cobrar), a
        UC da família e, em "Dependente(s)", quem era o titular. O comprovante é o termo de adesão
        que o novo titular assinou depois da troca (o `gz_contratos_clinica` o gera)."""
        novo = eventos[:1].titular_id
        antigo = eventos.sorted("id")[-1:].paciente_id - novo
        vinculo = self._gz_vinculo_titular(convenio, novo)
        termo = self.env["gz.contrato"]
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao", raise_if_not_found=False)
        if vinculo and tipo:
            termo = self.env["gz.contrato"].search([
                ("vinculo_id", "=", vinculo.id), ("estado", "=", "assinado"),
                ("tipo_id", "=", tipo.id),
                ("data_assinatura", ">=", eventos[:1].data - timedelta(minutes=5))],
                order="data_assinatura asc, id asc", limit=1)
        cpf = cpf_formatado(novo.vat) or "—"
        anterior = nome_seguro(antigo.name or "")
        return dict(self._gz_comprovante(termo, com_qr), **{
            "data": self._gz_dia_local(unidade, eventos[:1].data).strftime("%d/%m/%Y"),
            "tipo": "Troca de titular",
            "titular": nome_seguro(novo.name or ""),
            "cpf": cpf, "cpf_inteiro": cpf,
            "uc": self._gz_uc(vinculo),
            "dependentes": ("Antes: %s" % anterior) if anterior else "—",
            "c5": ("Antes: %s" % anterior) if anterior else "—",
            "c6": "Troca de titular",
            "cidade": self._gz_cidade(novo),
            # sem o termo assinado, a tela e o PDF dizem que falta (nunca "Assinado em papel")
            "termo_a_assinar": not termo,
        })

    @api.model
    def _gz_grupos(self, unidade, convenio, inicio, fim):
        """Os grupos (família e dia) com dependente, na ordem: {"titular", "dia", "tipo",
        "eventos", "quando"} — a base do relatório de inclusão e do "A enviar" (FR8)."""
        desde, ate = self._gz_limites_utc(unidade, inicio, fim)
        eventos = self.env["gz.clinica.vinculo.evento"].search([
            ("convenio_id", "=", convenio.id),
            # O5B (onda 5): a família que CHEGOU por troca de cooperativa também vai à cooperativa
            # nova — o titular como o contrato, os dependentes como inclusões
            ("tipo", "in", ("adesao", "inclusao", "troca_convenio")),
            ("data", ">=", desde), ("data", "<", ate)],
            order="data asc, id asc", limit=LINHAS_MAXIMO)
        grupos = {}
        ordem = []
        for evento in eventos:
            dia = self._gz_dia_local(unidade, evento.data)
            titular = evento.titular_id or evento.paciente_id
            chave_adesao = (titular.id, dia, "cadastro")
            if evento.tipo == "adesao" or (evento.tipo == "troca_convenio"
                                           and evento.paciente_id == titular):
                chave = chave_adesao
            else:
                chave = chave_adesao if chave_adesao in grupos else (titular.id, dia, "inclusao")
            if chave not in grupos:
                grupos[chave] = {"titular": titular, "dia": dia, "tipo": chave[2], "eventos": [],
                                 "quando": evento.data, "troca": False}
                ordem.append(chave)
            grupos[chave]["eventos"].append(evento)
            if evento.tipo == "troca_convenio":
                grupos[chave]["troca"] = True
        # A inclusão do mesmo dia que veio ANTES da adesão no laço (ordem por hora) junta-se a ela.
        for chave in list(ordem):
            titular_id, dia, tipo_linha = chave
            if tipo_linha == "inclusao" and (titular_id, dia, "cadastro") in grupos:
                grupos[(titular_id, dia, "cadastro")]["eventos"] += grupos.pop(chave)["eventos"]
                ordem.remove(chave)
        return [grupos[chave] for chave in ordem
                if any(self._gz_evento_de_dependente(evento, grupos[chave]["titular"])
                       for evento in grupos[chave]["eventos"])]

    @api.model
    def _gz_evento_de_dependente(self, evento, titular):
        """O evento entra como dependente da linha: a inclusão, ou a chegada por troca de
        cooperativa (O5B) de quem não é o titular."""
        return evento.tipo == "inclusao" or (evento.tipo == "troca_convenio"
                                             and evento.paciente_id != titular)

    @api.model
    def _gz_vinculo_titular(self, convenio, titular):
        return self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", titular.id), ("convenio_id", "=", convenio.id),
             ("tipo_titularidade", "=", "titular")], order="ativo desc, id desc", limit=1)

    @api.model
    def _gz_uc(self, vinculo):
        """A UC da família nos três relatórios (ENG-REL-5a): a da lista da cooperativa (`uc_id`),
        senão a digitada no vínculo — a mesma do lembrete "avise a cooperativa"."""
        return vinculo.uc_id.numero or vinculo.numero_identificacao or "—"

    @api.model
    def _gz_cidade(self, pessoa):
        return "/".join(x for x in (pessoa.city, pessoa.state_id.code) if x) or "—"

    @api.model
    def _gz_comprovante(self, termo, com_qr=True):
        """O comprovante da linha: o QR do termo assinado (só com `com_qr`), se ele tem a
        verificação eletrônica; "papel" quando foi assinado em papel (FR9: sem QR)."""
        papel = bool(termo) and termo.sudo().assinatura_meio == "papel"
        url = termo.request_id.gz_url_verificacao() \
            if termo and termo.request_id.codigo_verificacao and not papel else ""
        qr = "data:image/svg+xml;base64,%s" % base64.b64encode(qr_svg(url)).decode() \
            if url and com_qr else ""
        # V5 (dono, 10/11): `url` — a tela põe o QR com o link que abre a verificação (nova aba)
        return {"qr": qr, "tem_qr": bool(url), "url": url, "termo": termo.name or "",
                # FR9: "Assinado em papel (anexo)" na linha; o pacote leva o papel anexado
                "papel": papel,
                # FR6: o termo da linha (o pacote para o convênio leva o PDF assinado dele)
                "termo_id": termo.id or False}

    @api.model
    def _gz_linha(self, convenio, grupo, com_qr=True):
        titular = grupo["titular"]
        vinculo = self._gz_vinculo_titular(convenio, titular)
        parentescos = dict(PARENTESCO)
        dependentes, nomes, relacoes = [], [], []
        vinculos_dependentes = self.env["gz.clinica.paciente.convenio"]
        Linha = self.env["gz.clinica.adesao.dependente"]
        for evento in grupo["eventos"]:
            if not self._gz_evento_de_dependente(evento, titular):
                continue
            vinculos_dependentes |= evento.vinculo_id
            # O parentesco é o que o pedido do autoatendimento registrou (a inclusão feita direto
            # no Odoo não tem): só o nome.
            linha = Linha.search([("vinculo_id", "=", evento.vinculo_id.id)], order="id desc",
                                 limit=1)
            parentesco = parentescos.get(linha.parentesco or "", "")
            nome = nome_seguro(evento.paciente_id.name or "")
            nomes.append(nome)
            if parentesco and parentesco not in relacoes:
                relacoes.append(parentesco)
            dependentes.append("%s (%s)" % (nome, parentesco.lower()) if parentesco else nome)
        termo = self._gz_termo(vinculo, vinculos_dependentes, grupo["quando"],
                               grupo["tipo"] == "cadastro")
        cpf = cpf_formatado(titular.vat) or "—"
        return dict(self._gz_comprovante(termo, com_qr), **{
            "data": grupo["dia"].strftime("%d/%m/%Y"),
            "tipo": ("Troca de cooperativa" if grupo.get("troca") else
                     "Contrato novo" if grupo["tipo"] == "cadastro" else "Inclusão de dependente"),
            "titular": nome_seguro(titular.name or ""),
            # O10 (dono, 08/11 22:19): o CPF inteiro também no PDF e no pacote (a cooperativa
            # libera o cadastro pelo CPF e pela UC); `cpf_inteiro` fica pelo nome antigo da tela
            "cpf": cpf, "cpf_inteiro": cpf,
            "uc": self._gz_uc(vinculo),
            "dependentes": ", ".join(dependentes) or "—",
            "c5": ", ".join(nomes) or "—",
            "c6": ", ".join(relacoes) or "—",
            "cidade": self._gz_cidade(titular),
        })

    @api.model
    def _gz_termo(self, vinculo, dependentes, quando, adesao):
        """O termo ASSINADO da linha, assinado até o evento (o mais recente): na linha "Contrato
        novo", o termo de ADESÃO do titular (que leva os dependentes que entraram junto); na de
        inclusão, o termo que levou aqueles dependentes."""
        Contrato = self.env["gz.contrato"]
        if not vinculo:
            return Contrato
        dominio = [("vinculo_id", "=", vinculo.id), ("estado", "=", "assinado"),
                   ("data_assinatura", "<=", quando + timedelta(minutes=5))]
        ordem = "data_assinatura desc, id desc"
        if adesao:
            tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao", raise_if_not_found=False)
            if tipo:
                termo = Contrato.search(dominio + [("tipo_id", "=", tipo.id)], order=ordem,
                                        limit=1)
                if termo:
                    return termo
        if dependentes:
            return Contrato.search(dominio + [("dependente_vinculo_ids", "in", dependentes.ids)],
                                   order=ordem, limit=1)
        return Contrato

    # ── o cabeçalho ────────────────────────────────────────────────────
    @api.model
    def _gz_cabecalho(self, unidade, convenio, inicio, fim, tipo="inclusao"):
        tipo = tipo_relatorio(tipo)
        textos = TIPO_TEXTOS[tipo]
        endereco = ", ".join(x for x in (unidade.street, unidade.street2) if x)
        cidade = "/".join(x for x in (unidade.city, unidade.state_id.code) if x)
        recepcao = unidade._gz_adesao_recepcao()
        periodo = inicio.strftime("%d/%m/%Y") + (
            " a %s" % fim.strftime("%d/%m/%Y") if fim != inicio else "")
        return {
            "unidade": unidade._gz_adesao_nome_unidade(),
            "razao": unidade.name or "",
            "cnpj": unidade.vat or "",
            "endereco": " · ".join(x for x in (endereco, cidade) if x),
            "telefone": recepcao.get("numero") or unidade.phone or "",
            "convenio": convenio.name or "",
            "convenio_cnpj": convenio.vat or "",
            "convenio_cidade": "/".join(x for x in (convenio.city, convenio.state_id.code) if x),
            "periodo": periodo,
            # D-V6: o título e as duas colunas do tipo (o PDF é um só, genérico) e o selo da tela
            "relatorio": tipo,
            "titulo": textos["titulo"],
            "col5": textos["col5"],
            "col6": textos["col6"],
            "selo": self._gz_selo_convenio(unidade, convenio),
        }

    @api.model
    def _gz_selo_convenio(self, unidade, convenio):
        """ "Coopera · o da unidade Forquilhinha" (D-V6: cada unidade tem o seu convênio)."""
        nome = self.env["gz.recepcao.consulta"]._gz_convenio_nome(convenio)
        return "%s · o da unidade %s" % (nome, unidade._gz_adesao_nome_unidade() or "")

    @api.model
    def _gz_rodape(self, unidade):
        agora = datetime.now(unidade._gz_fuso())
        return "Gerado em %s às %s por %s" % (agora.strftime("%d/%m/%Y"), agora.strftime("%H:%M"),
                                             self.env.user.name or "")

    @api.model
    def _gz_info_convenio(self, convenio):
        rotulos = dict(convenio._fields["gz_rc_periodicidade"].selection)
        return {"periodicidade": rotulos.get(convenio.gz_rc_periodicidade, ""),
                "email": convenio.gz_rc_email_cooperativa or ""}

    # ── o pacote para o convênio (FR6) ──────────────────────────────────
    @api.model
    def _gz_pacote_nomes(self, convenio, inicio, fim, tipo="inclusao"):
        """(nome do relatório sem a extensão, nome do ZIP) — "Relatorio_COOPERA_17-10_a_23-10" e
        (pedido do dono, 24/10) o ZIP só com o CONVÊNIO (35 caracteres) e o INTERVALO de datas:
        "COOPERA_-_COOPERATIVA_PIONEIRA_DE_E_17-10-2026_a_23-10-2026.zip". D-V6: os de saída
        terminam com "_exclusao"/"_cancelamento" (o de inclusão continua como o dono pediu)."""
        tipo = tipo_relatorio(tipo)
        periodo = inicio.strftime("%d-%m") + (
            "_a_%s" % fim.strftime("%d-%m") if fim != inicio else "")
        convenio_nome = nome_de_arquivo(convenio.name, 30)
        intervalo = "%s_a_%s" % (inicio.strftime("%d-%m-%Y"), fim.strftime("%d-%m-%Y"))
        sufixo = "" if tipo == "inclusao" else "_%s" % tipo
        return ("Relatorio_%s_%s%s" % (convenio_nome, periodo, sufixo),
                "%s_%s%s.zip" % (nome_de_arquivo(convenio.name, 35), intervalo, sufixo))

    @api.model
    def _gz_pacote(self, unidade, convenio, inicio, fim, dados):
        """{"erro", "zip", "nome", "contratos", "faltaram", "papeis"} — o ZIP com o PDF do relatório (o
        mesmo do "Baixar relatório em PDF") e o PDF ASSINADO de cada termo das linhas (o mesmo do
        QR/comprovante da linha; um termo que aparece em duas linhas vai uma vez). Termo sem o PDF
        assinado, ou linha sem termo: entra no "LEIA-ME.txt", sem derrubar o pacote. Sem linhas, ou
        acima do teto: só o erro (nada de ZIP vazio)."""
        tipo = tipo_relatorio(dados.get("cab", {}).get("relatorio"))
        linhas = dados.get("linhas") or []
        if not linhas:
            return {"erro": PACOTE_SEM_LINHAS % TIPO_TEXTOS[tipo]["vazio"]}
        Contrato = self.env["gz.contrato"]
        termos, vistos = [], set()
        faltaram = []
        for linha in linhas:
            if not linha.get("termo_id"):
                faltaram.append("%s · %s: %s" % (
                    linha["data"], linha["titular"],
                    "sem termo digital (assinado em papel). Junte a cópia do papel."
                    if tipo == "inclusao" else "sem termo assinado no sistema."))
                continue
            if linha["termo_id"] in vistos:
                continue
            vistos.add(linha["termo_id"])
            termos.append((Contrato.browse(linha["termo_id"]), linha))
        if len(termos) > PACOTE_CONTRATOS_MAXIMO:
            return {"erro": PACOTE_GRANDE % PACOTE_CONTRATOS_MAXIMO}
        conteudo, formato = self._gz_pdf(unidade, {
            "cab": dados["cab"], "linhas": linhas, "rodape": dados["rodape"]})
        nome_relatorio, nome_zip = self._gz_pacote_nomes(convenio, inicio, fim, tipo)
        arquivos = [("%s.%s" % (nome_relatorio, "pdf" if formato == "pdf" else "html"), conteudo)]
        usados = {arquivos[0][0]}
        incluidos = self.env["gz.sign.request"]
        total = len(conteudo)
        papeis = 0
        for termo, linha in termos:
            assinatura = termo.request_id
            final = termo._gz_documento_final()
            if not final:
                faltaram.append("%s · %s · %s: o termo não tem o PDF assinado no sistema." % (
                    linha["data"], linha["titular"], termo.name or "termo"))
                continue
            pdf = base64.b64decode(final["conteudo"])
            total += len(pdf)
            if total > PACOTE_BYTES_MAXIMO:
                return {"erro": PACOTE_GRANDE % (len(incluidos) + papeis)}
            base = "%s_%s" % (nome_de_arquivo(termo.name, 30), nome_de_arquivo(linha["titular"]))
            # FR9: o termo assinado em papel leva "_papel". V5-PDF: é o termo COMPLETO, com o papel
            # assinado no lugar da folha de assinatura (`_gz_documento_final`, do gz_contratos);
            # só sem o PDF do termo vai o papel como foi anexado (foto ou PDF).
            extensao = "pdf"
            if final["meio"] == "papel":
                base += "_papel"
                extensao = {"image/jpeg": "jpg", "image/png": "png"}.get(final["mimetype"], "pdf")
            nome, n = "%s.%s" % (base, extensao), 2
            while nome in usados:
                nome, n = "%s_%d.%s" % (base, n, extensao), n + 1
            usados.add(nome)
            arquivos.append((nome, pdf))
            if final["meio"] == "papel":
                papeis += 1
                termo.sudo().message_post(body="Gestão de Contratos: pacote para o convênio (termo "
                                          "em papel), por %s" % self.env.user.name,
                                          subtype_xmlid="mail.mt_note")
            else:
                incluidos |= assinatura
        if faltaram:
            agora = datetime.now(unidade._gz_fuso())
            leia = ["Pacote para o convênio %s — %s — período %s" % (
                        dados["cab"].get("convenio", ""), TIPO_TEXTOS[tipo]["titulo"],
                        dados["cab"].get("periodo", "")),
                    "Gerado em %s por %s." % (agora.strftime("%d/%m/%Y às %H:%M"),
                                              self.env.user.name or ""),
                    "",
                    "Estes contratos do relatório NÃO vieram com o PDF assinado neste pacote:",
                    ""] + ["- %s" % texto for texto in faltaram] + [
                    "", "O relatório (%s) lista todas as linhas." % arquivos[0][0]]
            arquivos.append(("LEIA-ME.txt", ("\r\n".join(leia) + "\r\n").encode("utf-8")))
        with tempfile.SpooledTemporaryFile(max_size=PACOTE_MEMORIA) as temporario:
            with zipfile.ZipFile(temporario, "w", zipfile.ZIP_DEFLATED) as pacote:
                for nome, dados_arquivo in arquivos:
                    pacote.writestr(nome, dados_arquivo)
            temporario.seek(0)
            bruto = temporario.read()
        return {"erro": "", "zip": bruto, "nome": nome_zip, "contratos": incluidos,
                "faltaram": len(faltaram), "papeis": papeis}

    @api.model
    def _gz_pdf(self, unidade, dados):
        """(conteúdo, tipo) — PDF; nos testes, o Odoo devolve o HTML do relatório."""
        conteudo, tipo = self.env["ir.actions.report"].with_context(
            report_pdf_no_attachment=True)._render_qweb_pdf(
            "gz_portal_recepcao.action_relatorio_inclusao", res_ids=[unidade.id], data=dados)
        return conteudo, tipo

# -*- coding: utf-8 -*-
"""Obra 2011, tarefa OP (dono, 25/11) — a padronização das PORTAS do balcão.

"Muitos caminhos para as mesmas coisas, com métodos diferentes": todo "Editar contrato" leva à
ficha da família ("O que a pessoa quer fazer?", a porta única da O4A) pelo MESMO método
(`gz.recepcao.editar._gz_url_porta`); a busca por nome, CPF ou UC é UMA (`_gz_buscar`) com o
MESMO resultado (`busca_resultados`).

Aqui mora só o que o "Contrato de dependentes" precisa a mais: a busca de CONTRATOS (achar o
contrato para enviar ou baixar, sem mudar nada) devolve uma linha por FAMÍLIA no formato da lista
"Concluídos" (o MESMO template `linha_concluido` e a MESMA função `_gz_linha_resolvidos`). O achado
da busca é um vínculo, e a linha dos Concluídos parte do PEDIDO: o menor acréscimo é achar o pedido
aprovado mais recente da família na janela dos Concluídos (`_gz_dominio_aba(..., "resolvidos")`,
a mesma em que o "Baixar" e as "Notas" do pedido valem). Sem ele (contrato mais antigo, ou do
sistema anterior), a linha sai do termo assinado mais recente da família — o "Baixar" pelo endereço
da ficha (`/familia/<titular>/termo/<termo>`, que a porta da família confere) e sem "Notas" (o
histórico do pedido só abre na janela dos Concluídos: a porta `_gz_pedido_historico` não muda).
"""
from odoo import api, fields, models
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro

from .consultas import celular_formatado, cpf_formatado
from .dia import iniciais


class GzRecepcaoConsultaPortas(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_contratos_achados(self, unidade, busca):
        """{"linhas": [...], "pedidos": n} — uma linha por família (o titular de cada vínculo achado,
        sem repetir), no formato dos Concluídos; `pedidos` = os pedidos em andamento achados sem
        contrato ainda (cadastro novo: não têm linha aqui)."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        agora = fields.Datetime.now()
        linhas, vistos, pedidos = [], set(), 0
        for resultado in (busca or {}).get("resultados") or []:
            vinculo_id = resultado.get("vinculo_id")
            if not vinculo_id:
                pedidos += 1
                continue
            vinculo = Vinculo.browse(vinculo_id).exists()
            titular = vinculo._gz_vinculo_titular_da_familia() if vinculo else vinculo
            if not titular or titular.id in vistos \
                    or titular.convenio_id.convenio_company_id.id not in (unidade.id, False):
                continue
            vistos.add(titular.id)
            linhas.append(self._gz_linha_contrato(unidade, titular, agora))
        return {"linhas": linhas, "pedidos": pedidos}

    @api.model
    def _gz_linha_contrato(self, unidade, titular, agora=None):
        """A linha da família `titular` no formato dos Concluídos (as mesmas chaves). A situação é a
        do contrato hoje (o selo da ficha: ativo, em conferência, cancelado, falecido) e o "Editar
        contrato" leva à ficha (`_gz_url_porta`)."""
        titular = titular.sudo()
        agora = agora or fields.Datetime.now()
        Familia = self.env["gz.recepcao.familia"]
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            Domain("titular_vinculo_id", "=", titular.id)
            & self._gz_dominio_aba(unidade, "resolvidos", "aprovados", agora=agora),
            order="id desc", limit=1)
        if pedido:
            linha = dict(self._gz_linha_resolvidos(pedido, agora, None))
        else:
            linha = self._gz_linha_contrato_termo(unidade, titular)
        selo = Familia._gz_selo(unidade, titular, Familia._gz_pedido_aberto(unidade, titular))
        linha.update({
            "editar": self.env["gz.recepcao.editar"]._gz_url_porta(titular, unidade),
            "situacao": selo["texto"], "tom": selo["tom"], "titular_id": titular.id,
        })
        return linha

    @api.model
    def _gz_linha_contrato_termo(self, unidade, titular):
        """Sem pedido na janela dos Concluídos: a linha do termo ASSINADO mais recente da família
        (os "Contratos desta família" da ficha), com o "Baixar" da ficha."""
        pessoa = titular.paciente_id
        nome = nome_seguro(pessoa.name or "")
        itens = self.env["gz.recepcao.familia"]._gz_contratos(unidade, titular=titular)["itens"]
        termo = next((item for item in itens if item["baixar_url"]), None) or {}
        return {
            "id": 0, "numero": termo.get("numero") or "", "nome": nome, "iniciais": iniciais(nome),
            "tipo": termo.get("nome") or "Contrato",
            "res": termo.get("detalhe") or "Nenhum termo assinado no sistema novo",
            "pdf": bool(termo.get("baixar_url")), "pdf_url": termo.get("baixar_url") or "",
            "notas_url": "", "cpf": cpf_formatado(pessoa.vat),
            "uc": titular.uc_id.numero or titular.numero_identificacao or "",
            "celular": celular_formatado(pessoa.phone or ""), "whatsapp": False, "lembretes": [],
        }

    @api.model
    def _gz_busca_uma_familia(self, busca):
        """Q9 (obra 2811, aprovado pelo dono): a busca por CPF ou UC que acha UMA família só vai
        direto à ficha dela ("O que a pessoa quer fazer?") — o endereço, ou "" para mostrar a lista
        de sempre. Só quando TODO resultado tem a ficha (`editar`, `_gz_url_porta`): um pedido em
        andamento (o "Abrir pedido"), mais de uma família ou a lista cortada (`mais`) mostram a
        lista. Busca por nome: sempre a lista. Um resultado: a ficha com a pessoa em destaque;
        vários da MESMA família (a UC do titular e dos dependentes): a ficha sem destaque."""
        busca = busca or {}
        resultados = busca.get("resultados") or []
        if busca.get("tipo") not in ("cpf", "uc") or busca.get("mais") or not resultados:
            return ""
        enderecos = [r.get("editar") or "" for r in resultados]
        if not all(enderecos) or any(r.get("pedido_id") for r in resultados):
            return ""
        familias = {endereco.partition("?")[0] for endereco in enderecos}
        if len(familias) != 1:
            return ""
        return enderecos[0] if len(enderecos) == 1 else familias.pop()

    @api.model
    def _gz_buscar(self, unidade, texto):
        """As iniciais do avatar em cada resultado (o template da busca já as mostra; antes
        ficavam vazias) — a busca é a mesma em todas as portas."""
        busca = super()._gz_buscar(unidade, texto)
        for resultado in busca["resultados"]:
            resultado.setdefault("iniciais", iniciais(resultado.get("nome") or ""))
        return busca

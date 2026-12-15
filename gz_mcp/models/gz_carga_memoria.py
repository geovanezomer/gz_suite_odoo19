# -*- coding: utf-8 -*-
"""Carga inicial da memória de classificação, a partir das notas lidas.

**De onde saiu.** A leitura das 892 notas recebidas das cinco empresas
mostrou onze fornecedores de NF-e de produto respondendo por quase todo
o volume. Cada um tem destino contábil evidente para quem conhece a
operação — combustível de frota, material de reforma, suprimento
odontológico — e nenhum deles seria classificado sozinho pela memória,
que exige três notas do mesmo emitente antes de sugerir.

**Por que a memória não aprenderia sozinha.** Ela aprende no `_post` da
fatura. A base tem 892 notas recebidas e ZERO lançadas: não há de onde
aprender. É o problema do ovo e da galinha, e a carga inicial o resolve.

**O que este arquivo NÃO faz.** Não classifica nota nenhuma. Ele
alimenta a memória, e a memória SUGERE — a fatura continua nascendo em
rascunho, e quem confirma é gente.

MAPEAMENTO POR CNPJ, e não por nome
------------------------------------
Nome de fornecedor varia entre notas ("DENTAL BRASIL DIST.DE PRODUTOS
MEDICOS E" está truncado no cadastro da Receita). CNPJ não varia.
"""
import logging

from odoo import _, models

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# (CNPJ, nome de referência, código da conta, por quê)
#
# O código contábil é a chave de busca, não o id: id muda entre bases,
# código é o mesmo em qualquer instalação deste plano.
CARGA_INICIAL = [
    # ── Frota ────────────────────────────────────────────────────────
    # 84 notas, ticket médio de R$ 242, frequência quase diária. É
    # abastecimento de veículo — não há outra leitura possível para um
    # posto de combustível recebendo pagamento assim.
    ("05385830000106", "Posto Serafim", "3.01.01.07.01.45",
     "Abastecimento de frota"),
    ("28161876000139", "Posto Rota 101", "3.01.01.07.01.45",
     "Abastecimento em viagem"),

    # ── Reforma do imóvel ────────────────────────────────────────────
    # IMOBILIZADO, não despesa. O imóvel é alugado, então a conta é
    # Benfeitorias em Imóveis de Terceiros: a obra fica no ativo e
    # deprecia ao longo do contrato de locação, em vez de reduzir o
    # lucro de uma vez.
    #
    # Drywall de R$ 46 mil é divisória nova; material elétrico de
    # R$ 16 mil com 123 itens é instalação predial. Conserto pontual
    # iria para Conservação de Bens — a diferença é se aumenta a vida
    # útil do bem.
    ("13104701000112", "Crissil Drywall", "1.02.03.01.05",
     "Divisórias e forro — obra"),
    ("04094667000151", "Maderonchi", "1.02.03.01.05",
     "Material de construção — obra"),
    ("15354701000368", "Casa do Eletricista", "1.02.03.01.05",
     "Material elétrico — instalação predial"),

    # ── Clínica ──────────────────────────────────────────────────────
    # Suprimento consumido NO PROCEDIMENTO é custo direto: resina,
    # anestésico, luva. Entra na margem do serviço, não na despesa
    # administrativa — e é o que permite saber quanto custa cada
    # atendimento.
    ("25168590000197", "Dental Brasil", "3.01.01.03.01.03",
     "Suprimento odontológico consumido no atendimento"),

    # Assistência a equipamento é outra coisa: consertar a cadeira,
    # calibrar o autoclave. Existe mesmo sem paciente.
    ("83124982000150", "Dontotec", "3.01.01.07.01.49",
     "Manutenção de equipamento odontomédico"),

    # ── Veículos ─────────────────────────────────────────────────────
    # IMOBILIZADO. Duas notas de R$ 380 mil da Hall Motors, uma como
    # entrada e outra como saída, com três dias de diferença — a
    # memória sugere a conta, mas o LANÇAMENTO dessas duas pede
    # conferência humana: pode ser devolução e reemissão, e lançar as
    # duas dobraria o ativo.
    ("05405057000194", "Hall Motors", "1.02.03.01.08",
     "Aquisição de veículo"),
    ("60746402000161", "JC Motores", "1.02.03.01.08",
     "Aquisição de veículo"),
]


class AiToolCargaMemoria(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("memoria_carga_inicial")
    def _gz_memoria_carga_inicial(self, params):
        """Semeia a memória com o mapa extraído das notas lidas.

        Sem `aplicar=true`, apenas MOSTRA o que faria — a conta de cada
        fornecedor, se ele existe no cadastro e se já há memória. Ler
        antes de gravar é barato; desfazer classificação errada em 892
        notas não é.

        O registro entra com `origem='manual'`, que o distingue do que
        a memória aprendeu sozinha. Importa na hora de auditar por que
        uma sugestão apareceu.
        """
        empresa = self._gz_company()
        aplicar = bool(params.get("aplicar"))
        ocorrencias = int(params.get("ocorrencias") or 3)

        Partner = self._gz_env("res.partner", "read")
        Conta = self._gz_env("account.account", "read")
        Memoria = self.env["gz.conta.memoria"].sudo()

        linhas, faltando_parceiro, faltando_conta = [], [], []
        gravados = 0

        for cnpj, nome, codigo_conta, motivo in CARGA_INICIAL:
            conta = Conta.search([("code", "=", codigo_conta)], limit=1)
            if not conta:
                faltando_conta.append("%s (%s)" % (codigo_conta, nome))
                continue

            # Busca por DÍGITOS do CNPJ: o cadastro guarda com máscara
            # em alguns casos e sem em outros.
            parceiro = Partner.search([
                ("vat", "!=", False),
            ]).filtered(
                lambda p: "".join(c for c in (p.vat or "") if c.isdigit())
                == cnpj)[:1]

            if not parceiro:
                faltando_parceiro.append("%s — %s" % (nome, cnpj))
                continue

            ja_tem = Memoria.search_count([
                ("partner_id", "=", parceiro.id),
                ("company_id", "=", empresa.id),
                ("padrao_item", "=", False),
            ])

            linhas.append({
                "fornecedor": nome,
                "cnpj": cnpj,
                "parceiro_id": parceiro.id,
                "conta": "%s %s" % (conta.code or "", conta.name),
                "motivo": motivo,
                "ja_tinha_memoria": bool(ja_tem),
            })

            if aplicar:
                # `ocorrencias` alto de propósito: a memória só sugere
                # acima de 3, e uma carga que nasce com 1 seria inútil
                # até alguém lançar duas notas à mão — exatamente o que
                # esta carga existe para evitar.
                registros = Memoria.gz_registrar(
                    parceiro, conta, descricao=None, valor=0.0,
                    move_type="in_invoice", company=empresa,
                    origem="manual")
                for registro in registros:
                    if registro.ocorrencias < ocorrencias:
                        registro.ocorrencias = ocorrencias
                gravados += len(registros)

        resultado = {
            "sucesso": True,
            "empresa": empresa.name,
            "aplicado": aplicar,
            "fornecedores": linhas,
            "registros_gravados": gravados,
        }
        if faltando_parceiro:
            resultado["sem_cadastro"] = faltando_parceiro
            resultado["aviso_cadastro"] = _(
                "Estes fornecedores não estão cadastrados como parceiro. "
                "A memória é por parceiro — sem o cadastro não há onde "
                "gravar. Lance uma nota de cada um (o que cria o "
                "cadastro) e rode de novo.")
        if faltando_conta:
            resultado["sem_conta"] = faltando_conta

        if not aplicar:
            resultado["mensagem"] = _(
                "ENSAIO — nada foi gravado. %s fornecedor(es) prontos "
                "para semear. Repita com aplicar=true."
            ) % len(linhas)
        else:
            resultado["mensagem"] = _(
                "%s registro(s) de memória criados para %s fornecedor(es)."
            ) % (gravados, len(linhas))
        return resultado

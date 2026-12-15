# -*- coding: utf-8 -*-
"""Triagem da caixa de entrada de NF-e — FISCAL, não clínica.

**Aviso de nome.** Existe `gz.clinica.triagem` no `gz_clinica`, e é
outra coisa: triagem de PACIENTE, com sinais vitais e prioridade de
atendimento. Este arquivo trata de separar notas fiscais recebidas
entre as que dá para lançar em bloco e as que pedem olhar.

Não há colisão técnica — lá é um modelo, aqui é uma ferramenta MCP —,
mas quem procurar "triagem" no portfólio acha os dois. O nome fiscal
veio depois e ficou ambíguo; renomear o arquivo agora quebraria
imports sem ganho proporcional, então fica o aviso.

O problema
----------
A sincronização com a Focus trouxe a caixa cheia — nesta base, 93 notas de
uma vez. Lançar uma a uma pela prévia é correto e é lento; lançar tudo em
lote é rápido e é imprudente. A escolha entre as duas é falsa.

Na prática, a distribuição é sempre parecida: a maior parte são notas
recorrentes de fornecedores conhecidos, com valor dentro da faixa de
sempre — combustível, material de escritório, telefonia. O que exige
atenção é a minoria: fornecedor novo, valor fora do padrão, possível
duplicidade.

O que esta ferramenta faz
-------------------------
Separa as duas pilhas e explica cada decisão. A pilha rotineira pode ser
lançada com **um** consentimento; a pilha de exceção volta para revisão
humana, uma a uma, com o motivo escrito.

O critério é o mesmo do ``gz_anomalia`` — não há um segundo conjunto de
regras a manter. O que muda é o uso: lá os sinais informam uma decisão
que o humano já ia tomar; aqui eles decidem se o humano precisa ser
chamado.

O que ela deliberadamente não faz
---------------------------------
**Não lança nada.** Devolve a classificação e as listas de ids. O
lançamento continua sendo ``nfe_recebida_lancar``, com consentimento.
Separar a análise da escrita é o que permite ao usuário conferir a
triagem antes de autorizá-la — e é a mesma separação que existe entre
``conciliar_sugerir`` e ``conciliar_aplicar``.

**Não aprende sozinha.** Um fornecedor entra na pilha rotineira por ter
histórico, não por alguém ter "aprovado" a classificação antes. Memória
de decisões seria útil e é outro projeto; aqui ela criaria um caminho em
que uma classificação errada se perpetua.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# Notas acima deste valor nunca entram na pilha rotineira, mesmo com
# fornecedor conhecido e valor dentro do padrão. Materialidade: acima de
# um certo montante, o olho humano compensa o tempo.
TETO_ROTINA = 5000.0


class AiToolTriagem(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("nfe_recebidas_triar")
    def _gz_nfe_recebidas_triar(self, params):
        """Separa a caixa de entrada entre rotina e exceção.

        Parâmetros aceitos: ``limite`` (padrão 50), ``teto_rotina`` (padrão
        R$ 5.000), ``ids`` (para triar uma seleção específica).
        """
        Recebida = self._gz_env("gz.nfe.recebida", "read")
        teto = float(params.get("teto_rotina") or TETO_ROTINA)

        if params.get("ids"):
            notas = Recebida.browse(params["ids"]).exists()
        else:
            notas = Recebida.search(
                [
                    ("estado_lancamento", "=", "pendente"),
                    ("company_id", "=", self._gz_company().id),
                    # Canceladas ficam fora da triagem por padrão: não são
                    # trabalho pendente, são documento que não existe. Elas
                    # aparecem quando pedidas por ids explícitos.
                    ("aproveitavel", "=", True),
                ],
                order="data_emissao desc",
                limit=int(params.get("limite") or 50),
            )

        if not notas:
            return {
                "sucesso": True,
                "total": 0,
                "mensagem": _("Não há notas pendentes de lançamento."),
            }

        rotina, excecao = [], []
        for nota in notas:
            motivos, impeditivos = self._gz_avaliar_nota(nota, teto)
            registro = {
                "id": nota.id,
                "numero": nota.numero or "?",
                "emitente": nota.emitente_nome or "",
                "cnpj": nota.emitente_cnpj or "",
                "valor": float(nota.valor_total),
                "emissao": str(nota.data_emissao or ""),
                "manifestacao": nota.manifestacao,
                "prazo_dias": nota.prazo_dias,
            }
            if impeditivos:
                registro["motivos"] = impeditivos
                excecao.append(registro)
            else:
                registro["razao"] = motivos
                rotina.append(registro)

        # Sem ciência não há XML, e sem XML não há lançamento. Vale dizer
        # isso explicitamente: é o passo que trava a maior parte das caixas
        # recém-sincronizadas, e não é óbvio para quem chega agora.
        sem_ciencia = notas.filtered(lambda n: n.manifestacao == "pendente")

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "total": len(notas),
            "rotina": {
                "quantidade": len(rotina),
                "valor_total": round(sum(r["valor"] for r in rotina), 2),
                "notas": rotina,
                "orientacao": _(
                    "Fornecedores com histórico, valor dentro da faixa "
                    "habitual e abaixo de %.2f. Podem ser lançadas em lote "
                    "com uma confirmação, depois de registrada a ciência."
                ) % teto,
            },
            "excecao": {
                "quantidade": len(excecao),
                "valor_total": round(sum(r["valor"] for r in excecao), 2),
                "notas": excecao,
                "orientacao": _(
                    "Cada uma tem um motivo escrito. Reveja uma a uma pela "
                    "prévia de importação — não lance em lote."),
            },
            "pendentes_de_ciencia": len(sem_ciencia),
            "observacao": _(
                "A classificação olha histórico, valor e recorrência. Não "
                "olha mérito, contrato nem entrega: nota na pilha de rotina "
                "não é nota conferida, é nota sem sinal de anormalidade nos "
                "números."),
        }

    def _gz_avaliar_nota(self, nota, teto):
        """Devolve (razões para ser rotina, motivos para ser exceção)."""
        impeditivos, razoes = [], []

        # Situação na Receita vem antes de tudo: nota cancelada não é
        # exceção a revisar, é nota que não deve ser lançada. Colocá-la na
        # pilha de rotina produziria conta a pagar de documento inexistente.
        if not nota.aproveitavel:
            rotulo = dict(
                nota._fields["situacao_tipo"].selection
            ).get(nota.situacao_tipo, nota.situacao_tipo)
            impeditivos.append(_(
                "Nota %(situacao)s na Receita Federal. Não gera obrigação "
                "a pagar nem direito a crédito — não deve ser lançada. Se a "
                "operação ocorreu, cobre nota nova do fornecedor."
            ) % {"situacao": (rotulo or "").lower()})
            return razoes, impeditivos

        # CIÊNCIA VEM ANTES DE TUDO O MAIS.
        #
        # Sem manifestação, a Receita libera só o RESUMO — que traz
        # chave, emitente e valor, e não traz o bloco <cobr> com as
        # duplicatas. Lançar assim produz título único onde a nota tinha
        # quatro parcelas, e o erro só aparece no fluxo de caixa.
        #
        # Aparece antes do cadastro do parceiro porque a ordem da ação é
        # essa: dar ciência é um clique em lote, cadastrar fornecedor é
        # trabalho. Mandar cadastrar primeiro seria pedir o passo caro
        # antes do barato.
        #
        # A ciência é inócua — declara apenas que a empresa tomou
        # conhecimento — e existe ação em lote para ela na lista.
        if getattr(nota, "manifestacao", None) == "pendente":
            impeditivos.append(_(
                "Sem ciência: a Receita ainda não liberou o XML completo, "
                "então as PARCELAS da nota não são conhecidas. Dê ciência "
                "primeiro — é um clique, vale em lote, e destrava o "
                "cronograma de vencimentos."))
            return razoes, impeditivos

        if not nota.partner_id:
            impeditivos.append(_(
                "Emitente não está cadastrado como parceiro (CNPJ %s). "
                "Cadastre antes de lançar — o cadastro é o que liga a nota "
                "ao contas a pagar."
            ) % (nota.emitente_cnpj or "não informado"))
            return razoes, impeditivos

        if float(nota.valor_total) > teto:
            impeditivos.append(_(
                "Valor de %.2f acima do teto de rotina (%.2f)."
            ) % (float(nota.valor_total), teto))

        # Reaproveita os sinais do gz_anomalia — um só conjunto de regras.
        sinais = self._gz_sinais_de_anomalia(
            nota.partner_id,
            nota.valor_total,
            data=nota.data_emissao,
            move_type="in_invoice",
        )
        for sinal in sinais:
            if sinal["grave"] or sinal["tipo"] == "fornecedor_novo":
                impeditivos.append(sinal["mensagem"])

        if impeditivos:
            return razoes, impeditivos

        # Conta habitual: é a decisão que o operador teria de tomar de
        # qualquer forma. Sem ela, a nota não é rotina — é justamente o
        # caso em que falta decisão humana, que é o critério desta pilha.
        sugestao = self.env["gz.conta.memoria"].gz_sugerir(
            nota.partner_id, move_type="in_invoice",
            company=self._gz_company())
        if not sugestao:
            impeditivos.append(_(
                "Sem histórico de classificação para este fornecedor. "
                "Alguém precisa escolher a conta contábil desta vez — "
                "depois a escolha passa a ser sugerida sozinha."))
            return razoes, impeditivos
        if sugestao.get("indefinido"):
            impeditivos.append(_(
                "Fornecedor sem conta predominante: %(razao)s"
            ) % {"razao": sugestao["razao"]})
            return razoes, impeditivos

        razoes.append(_("Conta habitual: %(conta)s (%(n)s vez(es)).") % {
            "conta": sugestao["conta"], "n": sugestao["ocorrencias"]})

        historico = self.env["account.move"].sudo().search_count([
            ("partner_id", "=", nota.partner_id.id),
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("company_id", "=", self._gz_company().id),
        ])
        razoes.append(_(
            "Fornecedor com %(n)s nota(s) lançada(s), valor dentro da faixa "
            "habitual, abaixo do teto."
        ) % {"n": historico})
        return razoes, impeditivos

    @gz_mcp_tool("nfe_recebidas_previa")
    def _gz_nfe_recebidas_previa(self, params):
        """O que aconteceria ao lançar, SEM gravar nada.

        Antes só se descobria a conta depois de criar a fatura — em
        trinta notas, trinta rascunhos para conferir e talvez refazer.
        A prévia inverte: confere primeiro, lança depois.

        Diz também de ONDE veio a conta. "Memória" e "padrão da
        empresa" merecem atenções diferentes: a primeira já foi
        decidida por alguém; a segunda é o sistema chutando porque
        não sabia.
        """
        ids = params.get("ids")
        Recebida = self._gz_env("gz.nfe.recebida", "read")
        if ids:
            notas = Recebida.browse([int(i) for i in ids]).exists()
        else:
            dominio = [("estado_lancamento", "=", "pendente")]
            if params.get("desde"):
                dominio.append(("data_emissao", ">=", params["desde"]))
            if params.get("company_id"):
                dominio.append(
                    ("company_id", "=", int(params["company_id"])))
            notas = Recebida.search(
                dominio, order="company_id, data_emissao",
                limit=int(params.get("limit") or 100))
        previas = [n.gz_previa_lancamento() for n in notas]
        prontas = [p for p in previas if p["pronta_para_lancar"]]
        return {
            "total": len(previas),
            "prontas": len(prontas),
            "com_impedimento": len(previas) - len(prontas),
            "por_empresa": {
                emp: len([p for p in previas if p["empresa"] == emp])
                for emp in {p["empresa"] for p in previas}
            },
            "notas": previas,
        }

    @gz_mcp_tool("nfe_revincular_parceiros")
    def _gz_nfe_revincular_parceiros(self, params):
        """Adota as notas órfãs cujo CNPJ já tem cadastro.

        O `partner_id` era resolvido UMA vez, na importação. Quem
        cadastrava o fornecedor depois ficava com todas as notas
        anteriores órfãs — e nota sem parceiro NÃO LANÇA. O trabalho
        estava feito e o sistema continuava dizendo que não.
        """
        Recebida = self._gz_env("gz.nfe.recebida", "update")
        dominio = [("partner_id", "=", False),
                   ("emitente_cnpj", "!=", False)]
        if params.get("company_id"):
            dominio.append(
                ("company_id", "=", int(params["company_id"])))
        orfas = Recebida.search(
            dominio, limit=int(params.get("limit") or 500))
        adotadas, sem_cadastro = 0, {}
        for nota in orfas:
            nota._gz_parceiro_do_prestador()
            if nota.partner_id:
                adotadas += 1
            else:
                sem_cadastro.setdefault(
                    nota.emitente_cnpj,
                    nota.emitente_nome or "?")
        return {
            "orfas_analisadas": len(orfas),
            "vinculadas": adotadas,
            "sem_cadastro": [
                {"cnpj": k, "nome": v} for k, v in sem_cadastro.items()],
        }

    @gz_mcp_tool("nfe_recebidas_lancar_lote")
    def _gz_nfe_recebidas_lancar_lote(self, params):
        """Lança em lote as notas classificadas como rotina.

        Exige ``ids`` explícitos — não aceita "lance tudo que a triagem
        aprovou". O usuário confirma uma lista concreta, e a ferramenta
        reavalia cada nota antes de lançar: entre a triagem e a
        confirmação, a caixa pode ter mudado.
        """
        ids = params.get("ids")
        if not ids:
            raise UserError(_(
                "Informe os ids das notas a lançar. Rode nfe_recebidas_triar "
                "primeiro e confirme a lista com o usuário."))

        Recebida = self._gz_env("gz.nfe.recebida", "update")
        notas = Recebida.browse(ids).exists()
        if not notas:
            raise UserError(_("Nenhuma das notas informadas foi encontrada."))

        # TRAVA DE EMPRESA (08/09/2026) — nota de uma filial não se
        # lança em outra. A regra existia como instrução ao operador
        # ("não importe notas de uma filial em outra"), e instrução
        # não impede nada: bastava um id trocado na lista.
        #
        # A recusa é do LOTE inteiro, não só das notas divergentes:
        # lote que lança metade e recusa metade deixa o operador sem
        # saber o que aconteceu, e é pior que não lançar nada.
        empresas = notas.mapped("company_id")
        if len(empresas) > 1:
            raise UserError(_(
                "As notas são de empresas diferentes: %s.\n\n"
                "Um lançamento em lote é de UMA empresa. Separe a "
                "lista por empresa e rode uma vez para cada.")
                % ", ".join(empresas.mapped("display_name")))
        alvo = params.get("company_id")
        if alvo and int(alvo) != empresas.id:
            raise UserError(_(
                "As notas são de %(nota)s, mas o lote foi pedido para "
                "%(pedida)s. Nota de uma filial não se lança em "
                "outra.") % {
                    "nota": empresas.display_name,
                    "pedida": self.env["res.company"].browse(
                        int(alvo)).display_name})

        teto = float(params.get("teto_rotina") or TETO_ROTINA)
        recusadas = []
        for nota in notas:
            _razoes, impeditivos = self._gz_avaliar_nota(nota, teto)
            if impeditivos:
                recusadas.append({
                    "id": nota.id,
                    "numero": nota.numero or "?",
                    "motivos": impeditivos,
                })
        if recusadas:
            raise UserError(_(
                "%(n)s nota(s) da lista não passam mais na triagem e o lote "
                "foi recusado inteiro:\n\n%(lista)s\n\n"
                "Lance essas separadamente pela prévia, ou repita o lote "
                "sem elas."
            ) % {
                "n": len(recusadas),
                "lista": "\n".join(
                    "• %s: %s" % (r["numero"], r["motivos"][0])
                    for r in recusadas[:10]),
            })

        # Alçada sobre o total do lote.
        total = sum(float(n.valor_total) for n in notas)
        self._gz_verificar_alcada(
            total,
            _("Lançamento em lote de %s nota(s) de entrada") % len(notas),
            documento=notas[0],
            detalhes={
                _("Quantidade"): str(len(notas)),
                _("Total"): "%.2f" % total,
            },
        )

        lancadas, falhas = [], []
        for nota in notas:
            try:
                nota.action_lancar()
                lancadas.append({
                    "id": nota.id,
                    "numero": nota.numero or "?",
                    "move_id": nota.move_id.id,
                    "fatura": nota.move_id.name,
                })
            except UserError as exc:
                # Uma nota que falha não derruba as demais: numa caixa de
                # 90, perder o lote inteiro por causa de um XML mal formado
                # é pior do que reportar a falha e seguir.
                falhas.append({
                    "id": nota.id,
                    "numero": nota.numero or "?",
                    "motivo": str(exc),
                })

        return {
            "sucesso": not falhas,
            "lancadas": lancadas,
            "falhas": falhas,
            "resumo": _(
                "%(ok)s nota(s) lançada(s) em rascunho, %(erro)s com falha."
            ) % {"ok": len(lancadas), "erro": len(falhas)},
            "aviso": _(
                "As faturas ficaram em RASCUNHO. Revise e poste com "
                "move_lancar."),
        }

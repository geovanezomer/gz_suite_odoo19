# -*- coding: utf-8 -*-
"""Escrita em lote pelo MCP, em duas fases.

`update_record` aceita um `res_id` por chamada. Corrigir 204 contas mal
tipadas eram 204 chamadas; preencher `gz_linha_dfc` nas 1.093, inviável.
Esta ferramenta fecha esse teto.

**O que a torna defensável numa base contábil** não é o lote em si — é a
combinação de três coisas:

1. **Plano + token** (`gz.mcp.plano`): a primeira chamada não grava, só
   mostra o conjunto exato, uma amostra e os impedimentos previstos.
2. **Alçada por contagem**: `gz.alcada` mede valor, e reclassificar 204
   contas não tem valor — tem contagem. Sem esta segunda dimensão, todo
   lote passaria livre num ambiente sem limite financeiro configurado.
3. **Ensaio com savepoint**: os impedimentos são descobertos *rodando* a
   gravação e revertendo, não adivinhando. Um lote que passa em 189
   registros e bate numa `@api.constrains` no 190 reverte inteiro, e a
   mensagem culpa um registro que o operador nunca viu.

O ensaio é o que custa mais e o que mais paga: sem ele, "vai dar certo"
é palpite.
"""
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolLote(models.Model):
    _inherit = "ai.tool"

    # Teto absoluto por chamada. Acima disso o ensaio fica lento e a
    # amostra deixa de representar o conjunto — e um lote que ninguém
    # consegue conferir não deveria ser confirmado com um clique.
    _GZ_LOTE_MAXIMO = 500
    _GZ_LOTE_PADRAO = 200
    # Quantos registros a amostra mostra. Dez cabem numa leitura; cem
    # viram parede de texto que ninguém lê, o que anula o plano.
    _GZ_AMOSTRA = 10
    # Acima disto, o plano é apresentado em prosa agrupada antes de
    # qualquer confirmação. Não é limite técnico — é o ponto em que
    # conferir item a item deixa de ser possível.
    _GZ_LIMIAR_REVISAO = 20

    _GZ_OPERACOES = ("atualizar", "arquivar", "desarquivar")
    #: `excluir` e `desfazer` têm ferramentas próprias — não entram aqui
    #: para que ninguém consiga apagar passando um parâmetro a mais.

    # ── Ferramenta ───────────────────────────────────────────────────

    @gz_mcp_tool("gravar_lote")
    def _gz_gravar_lote(self, params):
        """Atualiza, arquiva ou desarquiva vários registros de uma vez."""
        token = params.get("token")
        if token:
            return self._gz_lote_aplicar(token)
        return self._gz_lote_planejar(params)

    # ── Fase 1: planejar ─────────────────────────────────────────────

    def _gz_lote_planejar(self, params):
        operacao = (params.get("operacao") or "atualizar").strip()
        if operacao not in self._GZ_OPERACOES:
            raise UserError(_(
                "Operação inválida: %(op)s. Use uma de: %(lista)s."
            ) % {"op": operacao, "lista": ", ".join(self._GZ_OPERACOES)})

        nome_modelo = params.get("model")
        if not nome_modelo:
            raise UserError(_("Informe model."))

        modelo = self._gz_env(nome_modelo, "update")
        registros = self._gz_lote_selecionar(modelo, params, operacao)
        if not registros:
            return {
                "plano": True,
                "modelo": nome_modelo,
                "operacao": operacao,
                "afetados": 0,
                "aviso": _(
                    "Nenhum registro corresponde ao critério. Confira o "
                    "domínio com search_records antes de planejar de novo."),
            }

        valores = self._gz_lote_valores(params, operacao, modelo)
        self._gz_alcada_por_contagem(len(registros), nome_modelo, operacao)

        impedimentos = self._gz_lote_ensaiar(registros, valores, operacao)
        viáveis = registros.filtered(
            lambda r: r.id not in {i["id"] for i in impedimentos})

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao=operacao,
            modelo=nome_modelo,
            res_ids=viáveis.ids,
            valores=valores,
            resumo=self._gz_lote_resumo_texto(viáveis, valores, operacao),
        )

        resultado = {
            "plano": True,
            "modelo": nome_modelo,
            "operacao": operacao,
            "afetados": len(viáveis),
            "amostra": self._gz_lote_amostra(viáveis),
            "valores": valores,
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
        }
        resultado.update(self._gz_bloco_empresas())
        if impedimentos:
            resultado["impedimentos"] = impedimentos
            resultado["aviso_impedimentos"] = _(
                "%(n)s registro(s) foram excluídos do plano porque o Odoo "
                "os recusaria. O token cobre apenas os viáveis."
            ) % {"n": len(impedimentos)}
        if len(viáveis) > self._GZ_LIMIAR_REVISAO:
            resultado["revisao_obrigatoria"] = _(
                "São %(n)s registros. Apresente o plano agrupado, em prosa, "
                "com a justificativa de cada bloco, e só confirme depois de "
                "o usuário concordar. Um lote grande errado só aparece "
                "depois, no balancete."
            ) % {"n": len(viáveis)}
        return resultado

    def _gz_lote_selecionar(self, modelo, params, operacao):
        """Recordset alvo, por ids explícitos ou por domínio."""
        ids = params.get("ids")
        domain = params.get("domain")
        if bool(ids) == bool(domain):
            raise UserError(_(
                "Informe ids OU domain, não os dois nem nenhum.\n\n"
                "Aceitar os dois obrigaria a escolher qual vence, e a "
                "escolha errada silenciosamente muda o conjunto."))

        limite = self._gz_inteiro(
            params.get("max_records"), "max_records",
            padrao=self._GZ_LOTE_PADRAO, minimo=1)
        if limite > self._GZ_LOTE_MAXIMO:
            raise UserError(_(
                "max_records acima do teto de %(teto)s por chamada.\n\n"
                "Fatie o conjunto — um lote que ninguém consegue conferir "
                "não deveria ser confirmado de uma vez."
            ) % {"teto": self._GZ_LOTE_MAXIMO})

        # Arquivar precisa enxergar ativos; desarquivar, inativos. Sem
        # active_test=False o desarquivamento não encontraria nada e
        # relataria "nenhum registro" — sintoma que parece critério
        # errado e é só invisibilidade.
        modelo = modelo.with_context(active_test=False)
        if ids:
            registros = modelo.browse([
                self._gz_inteiro(i, "ids", minimo=1) for i in ids]).exists()
        else:
            estrito = self._gz_modo_estrito(params)
            dominio = self._gz_validar_domain(domain, modelo, estrito)
            registros = modelo.search(dominio, limit=limite + 1)

        if len(registros) > limite:
            raise UserError(_(
                "O critério atinge mais de %(limite)s registros.\n\n"
                "Refine o domínio, ou aumente max_records até o teto de "
                "%(teto)s se tiver certeza. Conferir por search_records "
                "com count_only antes é mais barato que descobrir depois."
            ) % {"limite": limite, "teto": self._GZ_LOTE_MAXIMO})
        return registros

    def _gz_lote_valores(self, params, operacao, modelo):
        if operacao == "arquivar":
            self._gz_exige_campo_active(modelo)
            return {"active": False}
        if operacao == "desarquivar":
            self._gz_exige_campo_active(modelo)
            return {"active": True}

        valores = params.get("values") or {}
        if not valores:
            raise UserError(_(
                "Informe values para a operação 'atualizar'."))
        self._gz_recusar_campos_protegidos(modelo, valores)
        desconhecidos = [c for c in valores if c not in modelo._fields]
        if desconhecidos:
            raise UserError(_(
                "Campo(s) inexistente(s) em %(modelo)s: %(campos)s.\n\n"
                "Use model_schema para conferir os nomes técnicos e os "
                "valores aceitos."
            ) % {"modelo": modelo._name, "campos": ", ".join(desconhecidos)})
        return valores

    @api.model
    def _gz_exige_campo_active(self, modelo):
        if "active" not in modelo._fields:
            raise UserError(_(
                "%s não tem o campo 'active' e não pode ser arquivado.\n\n"
                "Para retirar de circulação um modelo sem 'active', a via "
                "é outra — normalmente um campo de estado."
            ) % modelo._name)

    # ── Ensaio ───────────────────────────────────────────────────────

    def _gz_lote_ensaiar(self, registros, valores, operacao):
        """Descobre o que o Odoo recusaria, gravando e revertendo.

        Um savepoint por registro, e não um para o lote inteiro: com um
        só, o primeiro erro aborta o ensaio e os demais impedimentos
        ficam escondidos — o operador corrige um, roda de novo, descobre
        o seguinte. Registro a registro custa mais e devolve a lista
        completa numa passada.

        `flush` dentro do savepoint é obrigatório: sem ele o `write` fica
        no cache do ORM e as `@api.constrains` e restrições SQL não
        chegam a rodar, que é justamente o que se quer testar.
        """
        impedimentos = []
        for registro in registros:
            try:
                with self.env.cr.savepoint():
                    registro.write(valores)
                    registro.flush_recordset()
                    raise _EnsaioOk()
            except _EnsaioOk:
                continue
            except Exception as exc:  # noqa: BLE001
                impedimentos.append({
                    "id": registro.id,
                    "nome": registro.display_name,
                    "motivo": str(exc)[:300],
                })
        if impedimentos:
            _logger.info(
                "GZ MCP lote: %s de %s registro(s) recusados no ensaio (%s).",
                len(impedimentos), len(registros), operacao)
        return impedimentos

    # ── Fase 2: aplicar ──────────────────────────────────────────────

    def _gz_modelo_do_plano(self, plano, operacao):
        """O modelo no contexto de empresa do PLANO, nao da sessao.

        **O defeito que isto corrige.** O plano guarda `company_id`
        desde sempre, mas a aplicacao o ignorava e usava a empresa da
        sessao. Numa base multiempresa isso quebra de forma confusa: o
        ENSAIO mostra o registro certo, e o APLICAR falha com "voce nao
        tem acesso de leitura" — porque o registro pertence a outra
        empresa.

        Aconteceu tres vezes numa unica sessao de implantacao, sempre
        em registro de filial. A mensagem do Odoo sugere "mude para a
        empresa X", mas nao ha como mudar: o token ja foi emitido, e
        refazer o plano so repetiria o erro.

        `with_company` sozinho NAO basta: ele define a empresa ATIVA,
        e a regra de acesso multiempresa olha `allowed_company_ids` no
        contexto. Precisa dos dois.
        """
        contexto = {"active_test": False}
        if plano.company_id:
            contexto["allowed_company_ids"] = [plano.company_id.id]
        modelo = self._gz_env(plano.modelo, operacao).with_context(
            **contexto)
        if plano.company_id:
            modelo = modelo.with_company(plano.company_id)
        return modelo

    def _gz_lote_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(token)

        modelo = self._gz_modelo_do_plano(plano, "update")
        registros = modelo.browse(plano.gz_ids).exists()

        sumiram = len(plano.gz_ids) - len(registros)
        if sumiram:
            plano.gz_marcar_falha(
                "%s registro(s) deixaram de existir" % sumiram)
            raise UserError(_(
                "%(n)s registro(s) do plano não existem mais.\n\nA base "
                "mudou desde o planejamento. Planeje de novo — aplicar "
                "parcialmente um plano que já não descreve a realidade é "
                "pior que recusar."
            ) % {"n": sumiram})

        valores = plano.gz_valores
        try:
            registros.write(valores)
            registros.flush_recordset()
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            raise UserError(_(
                "A gravação falhou e foi revertida inteira: %(erro)s\n\n"
                "Nada foi gravado. O ensaio não previu esta recusa — a "
                "base pode ter mudado desde o planejamento."
            ) % {"erro": str(exc)[:400]})

        # Correlação da trilha: o log da chamada existe em `ai.tool.log`,
        # mas nada no registro dizia que a alteração veio do MCP. Sem
        # isto, "o que o assistente mudou" não se responde olhando o
        # documento — só cruzando horários.
        self._gz_lote_marcar_origem(registros, plano)

        resultado = {
            "aplicado": True,
            "modelo": plano.modelo,
            "operacao": plano.operacao,
            "gravados": len(registros),
            "valores": valores,
            "token": token,
        }
        plano.gz_marcar_aplicado(resultado)
        resultado.update(self._gz_bloco_empresas())
        _logger.info("GZ MCP lote aplicado: %s em %s registro(s) de %s.",
                     plano.operacao, len(registros), plano.modelo)
        return resultado

    def _gz_lote_marcar_origem(self, registros, plano):
        """Registra no chatter que a alteração veio do MCP.

        Só onde há chatter — a maioria dos modelos de cadastro não herda
        `mail.thread`, e forçar seria pior que a ausência.
        """
        if not hasattr(registros, "message_post"):
            return
        corpo = _(
            "Alterado em lote pelo assistente MCP (plano %(token)s, "
            "%(qtd)s registro[s], operação %(op)s)."
        ) % {"token": plano.token, "qtd": plano.quantidade,
             "op": plano.operacao}
        for registro in registros:
            try:
                registro.message_post(body=corpo)
            except Exception:  # noqa: BLE001
                # Chatter é trilha, não a operação. Falhar aqui não pode
                # desfazer uma gravação já validada.
                _logger.debug("GZ MCP lote: chatter indisponível em %s",
                              registro, exc_info=True)
                return

    # ── Excluir e desfazer ───────────────────────────────────────────

    @gz_mcp_tool("excluir_lote")
    def _gz_excluir_lote(self, params):
        """Exclui vários registros de uma vez, em duas fases."""
        token = params.get("token")
        if token:
            return self._gz_excluir_aplicar(token)

        nome_modelo = params.get("model")
        if not nome_modelo:
            raise UserError(_("Informe model."))
        modelo = self._gz_env(nome_modelo, "delete")
        registros = self._gz_lote_selecionar(
            modelo, params, "excluir")
        if not registros:
            return {"plano": True, "modelo": nome_modelo, "afetados": 0,
                    "aviso": _("Nenhum registro corresponde ao critério.")}

        self._gz_alcada_por_contagem(len(registros), nome_modelo, "excluir")
        impedimentos = self._gz_impedimentos_de_exclusao(registros)
        viáveis = registros.filtered(
            lambda r: r.id not in {i["id"] for i in impedimentos})

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="excluir", modelo=nome_modelo, res_ids=viáveis.ids,
            valores={}, resumo=_("excluir %s registro(s)") % len(viáveis))

        resultado = {
            "plano": True,
            "modelo": nome_modelo,
            "operacao": "excluir",
            "afetados": len(viáveis),
            "amostra": self._gz_lote_amostra(viáveis),
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "aviso_irreversivel": _(
                "EXCLUSÃO NÃO TEM DESFAZER. Onde houver alternativa, "
                "arquivar preserva o histórico e produz o mesmo efeito "
                "prático."),
        }
        resultado.update(self._gz_bloco_empresas())
        if impedimentos:
            resultado["impedimentos"] = impedimentos
        if len(viáveis) > self._GZ_LIMIAR_REVISAO:
            resultado["revisao_obrigatoria"] = _(
                "São %s registros a EXCLUIR. Apresente a lista ao usuário "
                "e confirme antes do token.") % len(viáveis)
        return resultado

    def _gz_impedimentos_de_exclusao(self, registros):
        """O que o Odoo recusaria apagar, descoberto antes.

        Para `account.move` a regra é dura e existe por bom motivo: desde
        a v17 o `_unlink_forbid_parts_of_chain` impede apagar lançamento
        numerado que não seja o último da cadeia de sequência — buraco na
        numeração fiscal é problema de auditoria, não de banco de dados.

        Postado nunca é apagável pelo lote: para isso existe
        `documento_desfazer`, que estorna pelo caminho correto.
        """
        impedimentos = []
        for registro in registros:
            motivo = None
            estado = getattr(registro, "state", None)
            if registro._name == "account.move" and estado != "draft":
                motivo = _(
                    "lançamento em estado '%s' — postado não se apaga, "
                    "se estorna (use documento_desfazer)") % estado
            elif getattr(registro, "reconciled", False):
                motivo = _("registro conciliado")
            if motivo:
                impedimentos.append({
                    "id": registro.id,
                    "nome": registro.display_name,
                    "motivo": motivo,
                })
        return impedimentos

    def _gz_excluir_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(token, operacao="excluir")
        modelo = self._gz_modelo_do_plano(plano, "delete")
        registros = modelo.browse(plano.gz_ids).exists()
        if len(registros) != len(plano.gz_ids):
            plano.gz_marcar_falha("registros sumiram")
            raise UserError(_(
                "Parte dos registros já não existe. Planeje de novo."))

        nomes = [r.display_name for r in registros[:10]]
        try:
            registros.unlink()
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            raise UserError(_(
                "A exclusão falhou e foi revertida inteira: %s\n\n"
                "Nada foi apagado.") % str(exc)[:400])

        resultado = {"aplicado": True, "modelo": plano.modelo,
                     "excluidos": len(plano.gz_ids), "amostra": nomes}
        plano.gz_marcar_aplicado(resultado)
        _logger.info("GZ MCP: %s registro(s) excluído(s) de %s.",
                     len(plano.gz_ids), plano.modelo)
        return resultado

    @gz_mcp_tool("documento_desfazer")
    def _gz_documento_desfazer(self, params):
        """Estorna e limpa um lançamento pelo caminho correto.

        Wrapper sobre `action_gz_cancelar_e_limpar`, que já existe no
        `gz_financeiro_br` e já faz certo: estorna pelo wizard
        `account.move.reversal`, concilia o par original/estorno,
        verifica impedimentos e datas de bloqueio, e só apaga o que é
        apagável.

        Escrever de novo aqui seria reimplementar — pior, seria
        reimplementar sem os cuidados que aquele método acumulou.
        """
        move_ids = params.get("move_ids") or (
            [params["move_id"]] if params.get("move_id") else [])
        if not move_ids:
            raise UserError(_("Informe move_id ou move_ids."))

        Move = self._gz_env("account.move", "update")
        moves = Move.browse([int(i) for i in move_ids]).exists()
        if not moves:
            raise UserError(_("Lançamento(s) não encontrado(s)."))
        if not hasattr(moves, "action_gz_cancelar_e_limpar"):
            raise UserError(_(
                "Esta operação depende do módulo gz_financeiro_br, que "
                "não está instalado."))

        token = params.get("token")
        if not token:
            return self._gz_desfazer_plano(moves, params)

        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="desfazer")
        moves = Move.browse(plano.gz_ids).exists()
        self._gz_verificar_alcada(
            sum(abs(m.amount_total) for m in moves),
            _("Estorno de %s lançamento(s)") % len(moves),
            documento=moves[:1],
        )
        resultado = moves.action_gz_cancelar_e_limpar()
        plano.gz_marcar_aplicado({"moves": moves.ids})
        return {"aplicado": True, "movimentos": len(moves),
                "resultado": resultado,
                **self._gz_bloco_empresas()}

    def _gz_desfazer_plano(self, moves, params):
        """Mostra a cadeia inteira antes de desfazer.

        É a operação com maior distância entre o que o pedido parece e o
        que ele toca: um estorno mexe no lançamento, nos títulos
        vinculados, nas conciliações, no pagamento que fica órfão e,
        quando há nota, no documento fiscal na prefeitura.
        """
        cadeia = []
        for move in moves:
            linhas = move.line_ids
            cadeia.append({
                "id": move.id,
                "nome": move.name,
                "estado": move.state,
                "tipo": move.move_type,
                "parceiro": move.partner_id.display_name or "",
                "valor": abs(move.amount_total),
                "conciliado": bool(linhas.filtered("reconciled")),
                "pagamento_vinculado": bool(
                    getattr(move, "matched_payment_ids", False)),
                "nota_fiscal": getattr(move, "l10n_br_fiscal_state", "") or "",
            })
        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="desfazer", modelo="account.move", res_ids=moves.ids,
            valores={}, resumo=_("desfazer %s lançamento(s)") % len(moves))

        resultado = {
            "plano": True,
            "operacao": "desfazer",
            "afetados": len(moves),
            "cadeia": cadeia,
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "aviso": _(
                "Estornar mexe no lançamento, nos títulos vinculados, nas "
                "conciliações e no pagamento. Onde houver nota fiscal "
                "autorizada, ela precisa ser cancelada na prefeitura "
                "SEPARADAMENTE — o estorno contábil não cancela documento "
                "fiscal."),
        }
        resultado.update(self._gz_bloco_empresas())
        return resultado

    # ── Alçada por contagem ──────────────────────────────────────────

    def _gz_alcada_por_contagem(self, quantidade, modelo, operacao):
        """Segunda dimensão da alçada: número de registros.

        `_gz_verificar_alcada` mede valor financeiro. Reclassificar 204
        contas não tem valor, então passaria livre por lá — e num
        ambiente sem limite configurado, todo lote passaria livre por
        qualquer critério. Esta é a barreira que sobra.
        """
        usuario = self.env["res.users"].browse(self._effective_uid())
        limite = getattr(usuario, "gz_alcada_registros", 0) or 0
        if not limite or quantidade <= limite:
            return True
        raise UserError(_(
            "Lote acima da sua alçada por número de registros.\n\n"
            "Operação: %(op)s em %(modelo)s\n"
            "Registros: %(qtd)s\n"
            "Sua alçada: %(limite)s\n\n"
            "Fatie o conjunto ou peça ajuste do limite. Nada foi gravado."
        ) % {"op": operacao, "modelo": modelo,
             "qtd": quantidade, "limite": limite})

    # ── Apresentação ─────────────────────────────────────────────────

    def _gz_lote_amostra(self, registros):
        return [{"id": r.id, "nome": r.display_name}
                for r in registros[:self._GZ_AMOSTRA]]

    def _gz_lote_resumo_texto(self, registros, valores, operacao):
        amostra = ", ".join(r.display_name for r in registros[:5])
        return "%s: %s registro(s) [%s...] -> %s" % (
            operacao, len(registros), amostra, valores)


class _EnsaioOk(Exception):
    """Sinaliza que o ensaio passou, forçando o rollback do savepoint.

    O savepoint do Odoo só reverte quando o bloco sai por exceção. Sair
    normalmente confirmaria a gravação — que é exatamente o que um ensaio
    não pode fazer. Levantar de propósito é o jeito de reverter sem
    depender de API interna do cursor.
    """

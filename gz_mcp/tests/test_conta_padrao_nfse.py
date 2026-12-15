# -*- coding: utf-8 -*-
"""Conta padrão da NFS-e e aprendizado da correção manual.

08/09/2026: "Lançar Fatura" a partir do XML falhava com "Conta
necessária ausente na linha contábil". A cadeia era memória → mapa de
código → nada, e numa base sem histórico nenhuma das duas responde.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp")
class TestContaPadraoNfse(TransactionCase):

    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.conta = self.env["account.account"].search([
            ("account_type", "in", ("expense", "expense_direct_cost")),
            ("active", "=", True),
        ], limit=1)
        if not self.conta:
            self.skipTest("base sem plano de contas de despesa")

    def test_conta_padrao_fecha_a_cadeia(self):
        """Sem memória e sem mapa, a padrão responde."""
        self.company.gz_conta_padrao_nfse_id = self.conta.id
        nota = self.env["gz.nfe.recebida"].sudo().new({
            "company_id": self.company.id,
            "codigo_servico": False,
        })
        self.assertEqual(
            nota._gz_conta_do_codigo_servico(), self.conta,
            "A conta padrão é o último elo — sem ela o lançamento "
            "falha e a nota não entra nem para conferência")

    def test_sem_padrao_devolve_nada_sem_estourar(self):
        """Não configurada: devolve None e o Odoo dá a mensagem dele.

        O importante é NÃO levantar exceção aqui — o erro tem de vir
        do lançamento, com o contexto da fatura, não de um método de
        sugestão de conta.
        """
        self.company.gz_conta_padrao_nfse_id = False
        nota = self.env["gz.nfe.recebida"].sudo().new({
            "company_id": self.company.id,
            "codigo_servico": False,
        })
        self.assertFalse(nota._gz_conta_do_codigo_servico())

    def test_padrao_e_por_empresa(self):
        """Regra da casa: o que vale para uma vale para as cinco,
        mas a conta de cada uma é a dela."""
        self.assertIn(
            "gz_conta_padrao_nfse_id",
            self.env["res.company"]._fields,
            "A conta tem de viver na empresa, não num parâmetro "
            "global — cinco empresas, cinco planos de conta")

    def test_correcao_manual_alimenta_a_memoria(self):
        """O ciclo que faltava: corrigir aqui ensina a próxima."""
        if "gz.conta.memoria" not in self.env:
            self.skipTest("memória de conta ausente")
        parceiro = self.env["res.partner"].create({
            "name": "Prestador Aprendizado"})
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": parceiro.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Assessoria de marketing",
                "quantity": 1, "price_unit": 1000.0,
                "account_id": self.conta.id})],
        })
        # Sem nota de origem, NÃO aprende: fatura manual pode ter
        # conta escolhida por motivo pontual.
        outra = self.env["account.account"].search([
            ("account_type", "in", ("expense", "expense_direct_cost")),
            ("id", "!=", self.conta.id), ("active", "=", True),
        ], limit=1)
        if not outra:
            self.skipTest("base com uma conta de despesa só")
        antes = self.env["gz.conta.memoria"].search_count([
            ("partner_id", "=", parceiro.id)])
        fatura.write({"invoice_line_ids": [
            (1, fatura.invoice_line_ids[0].id, {"account_id": outra.id})]})
        depois = self.env["gz.conta.memoria"].search_count([
            ("partner_id", "=", parceiro.id)])
        self.assertEqual(
            antes, depois,
            "Fatura sem NFS-e de origem não pode ensinar — seria "
            "aprender a exceção como se fosse a regra")


@tagged("post_install", "-at_install", "gz_mcp")
class TestCienciaNaoValeParaNfse(TransactionCase):
    """Ciência é instituto de NF-e, não de NFS-e — 08/09/2026.

    A trava do download de XML exigia manifestação dos DOIS tipos.
    Nota de serviço não tem manifestação do destinatário: o instituto
    é do Ambiente Nacional da NF-e (modelo 55), onde a Receita
    entrega só o resumo até alguém declarar ciência.

    O lançamento já desviava (`_lancar_nfse`); o download não tinha o
    mesmo desvio, e a incoerência só aparecia no clique de
    "Baixar XML".
    """

    def _nota(self, tipo):
        return self.env["gz.nfe.recebida"].sudo().create({
            "chave": ("CIENC%s" % tipo).ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": tipo,
            "situacao": "autorizada",
            "manifestacao": "pendente",
        })

    def test_nfse_nao_exige_ciencia_para_o_xml(self):
        from odoo.exceptions import UserError
        nota = self._nota("nfse")
        try:
            nota._baixar_arquivo("xml")
        except UserError as erro:
            self.assertNotIn(
                "ciência", str(erro).lower(),
                "NFS-e não tem manifestação — a trava não pode "
                "aparecer aqui")
        except Exception:
            # Falha de rede/API é esperada num teste sem Focus; o que
            # importa é NÃO ser a trava de ciência.
            pass

    def test_nfe_continua_exigindo(self):
        from odoo.exceptions import UserError
        nota = self._nota("nfe")
        with self.assertRaises(UserError) as ctx:
            nota._baixar_arquivo("xml")
        self.assertIn("ciência", str(ctx.exception).lower(),
                      "Para NF-e a exigência é real e continua valendo")


@tagged("post_install", "-at_install", "gz_mcp")
class TestAnexoNaFatura(TransactionCase):
    """XML e PDF vão para a FATURA, não só para a nota — 08/09/2026.

    O `_baixar_arquivo` já existia e funcionava; o lançamento não o
    chamava. E mesmo na NF-e, onde era chamado, o anexo nascia com
    `res_model = 'gz.nfe.recebida'` — ficava na nota. O arquivo
    EXISTIA, só não no lugar onde se procura.
    """

    def setUp(self):
        super().setUp()
        self.nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "ANEXO".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
            "situacao": "autorizada",
        })

    def test_sem_fatura_nao_faz_nada(self):
        self.assertEqual(
            self.nota._gz_anexar_documentos_na_fatura(), 0,
            "Sem move_id não há onde anexar")

    def test_vincula_o_anexo_existente_a_fatura(self):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env.ref("base.main_partner").id,
        })
        anexo = self.env["ir.attachment"].create({
            "name": "nota.xml",
            "raw": b"<xml/>",
            "res_model": "gz.nfe.recebida",
            "res_id": self.nota.id,
        })
        self.nota.sudo().write({"move_id": move.id, "xml_id": anexo.id})
        self.nota._gz_anexar_documentos_na_fatura()
        anexo.invalidate_recordset()
        self.assertEqual(anexo.res_model, "account.move")
        self.assertEqual(anexo.res_id, move.id,
                         "O arquivo tem de passar a pertencer à fatura")

    def test_nao_duplica_ao_relancar(self):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env.ref("base.main_partner").id,
        })
        anexo = self.env["ir.attachment"].create({
            "name": "nota.xml", "raw": b"<xml/>",
            "res_model": "gz.nfe.recebida", "res_id": self.nota.id,
        })
        self.nota.sudo().write({"move_id": move.id, "xml_id": anexo.id})
        self.nota._gz_anexar_documentos_na_fatura()
        self.nota._gz_anexar_documentos_na_fatura()
        total = self.env["ir.attachment"].search_count([
            ("res_model", "=", "account.move"),
            ("res_id", "=", move.id),
            ("name", "=", "nota.xml"),
        ])
        self.assertEqual(total, 1, "Relançar não pode duplicar")

    def test_falha_no_download_nao_derruba(self):
        """Focus fora do ar não pode impedir a contabilidade."""
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env.ref("base.main_partner").id,
        })
        self.nota.sudo().write({"move_id": move.id})
        # Sem xml_id e sem API configurada, o download falha — e o
        # método tem de devolver 0 em vez de levantar.
        self.assertEqual(
            self.nota._gz_anexar_documentos_na_fatura(), 0)
        corpo = " ".join(move.message_ids.mapped("body"))
        self.assertIn("anexar", corpo.lower(),
                      "O chatter tem de registrar o que ficou pendente")


@tagged("post_install", "-at_install", "gz_mcp")
class TestChatterDaNota(TransactionCase):
    """A nota tem chatter — 08/09/2026.

    Editar o total de uma fatura vinda de nota derrubava a GRAVAÇÃO:
    o rastro da edição chamava `message_post` num modelo sem
    `mail.thread`. O registro que existe para a conferência não se
    perder impedia a edição de acontecer.
    """

    def test_nota_tem_message_post(self):
        nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "CHAT".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
        })
        nota.message_post(body="teste de trilha")
        self.assertTrue(nota.message_ids,
                        "Documento fiscal precisa de trilha própria")

    def test_editar_fatura_de_nota_nao_quebra(self):
        """O caso exato que apareceu em produção."""
        parceiro = self.env["res.partner"].create({"name": "Editado"})
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": parceiro.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Serviço", "quantity": 1,
                "price_unit": 1000.0})],
        })
        nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "EDIT".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
            "move_id": move.id,
        })
        move.sudo().gz_total_original = 1000.0
        # Mudar o total dispara o rastro — não pode levantar.
        move.write({"invoice_line_ids": [
            (1, move.invoice_line_ids[0].id, {"price_unit": 900.0})]})
        self.assertTrue(nota.message_ids,
                        "A divergência tem de ficar registrada na nota")


@tagged("post_install", "-at_install", "gz_mcp")
class TestRevinculoEPrevia(TransactionCase):
    """Notas órfãs e prévia do lançamento — 08/09/2026.

    43 notas de três CNPJs recém-cadastrados estavam sem parceiro: o
    `partner_id` era resolvido UMA vez, na importação, e quem
    cadastrava o fornecedor depois ficava com o passado órfão. Nota
    sem parceiro NÃO LANÇA.
    """

    def setUp(self):
        super().setUp()
        self.nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "ORFA".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
            "situacao": "autorizada",
            "emitente_cnpj": "99887766000155",
            "emitente_nome": "PRESTADOR ORFAO LTDA",
            "valor_total": 1000.0,
        })

    def test_nota_nasce_orfa_se_nao_ha_cadastro(self):
        self.assertFalse(self.nota.partner_id)

    def test_cadastrar_o_fornecedor_adota_as_orfas(self):
        """O caso real: cadastro depois da importação."""
        parceiro = self.env["res.partner"].create({
            "name": "PRESTADOR ORFAO LTDA",
            "vat": "99887766000155",
            "supplier_rank": 1,
        })
        self.nota.invalidate_recordset()
        self.assertEqual(
            self.nota.partner_id, parceiro,
            "Cadastrar o fornecedor tem de adotar as notas anteriores")

    def test_cnpj_formatado_tambem_casa(self):
        """O CNPJ da nota vem sem pontuação; o do cadastro, com."""
        parceiro = self.env["res.partner"].create({
            "name": "Formatado", "vat": "99.887.766/0001-55"})
        self.nota.invalidate_recordset()
        self.assertEqual(self.nota.partner_id, parceiro)

    def test_nao_rouba_nota_ja_vinculada(self):
        """Nota apontada a outro parceiro de propósito fica quieta."""
        outro = self.env["res.partner"].create({"name": "Outro"})
        self.nota.sudo().partner_id = outro.id
        self.env["res.partner"].create({
            "name": "Homonimo", "vat": "99887766000155"})
        self.nota.invalidate_recordset()
        self.assertEqual(
            self.nota.partner_id, outro,
            "Vínculo existente pode ter sido decidido por alguém")

    def test_previa_nao_grava_nada(self):
        antes = self.env["account.move"].search_count([])
        previa = self.nota.gz_previa_lancamento()
        self.assertEqual(
            antes, self.env["account.move"].search_count([]),
            "Prévia não pode criar fatura")
        self.assertIn("pronta_para_lancar", previa)
        self.assertIn("conta_origem", previa)

    def test_previa_explica_o_impedimento(self):
        previa = self.nota.gz_previa_lancamento()
        if not previa["pronta_para_lancar"]:
            self.assertTrue(
                previa["impedimento"],
                "Dizer que não está pronta sem dizer por quê é "
                "obrigar o operador a adivinhar")

    def test_lote_recusa_empresas_misturadas(self):
        """'Não importe notas de uma filial em outra' vira recusa."""
        outra = self.env["res.company"].search(
            [("id", "!=", self.env.company.id)], limit=1)
        if not outra:
            self.skipTest("base com uma empresa só")
        nota2 = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "OUTRA".ljust(44, "0"),
            "company_id": outra.id,
            "tipo_documento": "nfse",
            "emitente_cnpj": "11222333000144",
        })
        tool = self.env["ai.tool"]
        from odoo.exceptions import UserError
        with self.assertRaises(UserError) as ctx:
            tool._gz_nfe_recebidas_lancar_lote(
                {"ids": [self.nota.id, nota2.id]})
        self.assertIn("empresas diferentes", str(ctx.exception))


@tagged("post_install", "-at_install", "gz_mcp")
class TestProdutoPadraoNoLancamento(TransactionCase):
    """O produto padrão é USADO, não só configurado — 08/09/2026.

    A auditoria achou o campo criado, exposto na tela e lido apenas
    pela prévia: o lançamento nunca o consultava. Configuração que não
    faz nada é pior que configuração nenhuma, porque o operador
    confia nela.
    """

    def test_campo_e_lido_pelo_lancamento(self):
        """Guarda contra o defeito voltar num refactor."""
        import inspect
        from odoo.addons.gz_mcp.models import gz_nfe_recebida
        fonte = inspect.getsource(
            gz_nfe_recebida.GzNfeRecebida._lancar_nfse)
        self.assertIn(
            "gz_produto_padrao_nfse_id", fonte,
            "O lançamento tem de consultar o produto padrão — senão "
            "o campo na tela é decoração")

    def test_produto_nao_traz_impostos(self):
        """Retenção viria em dobro: a do produto + a linha negativa.

        O valor que vale é o da PREFEITURA, que veio na nota — é ele
        que o prestador recebe a menos e contra o qual a guia é
        recolhida.
        """
        import inspect
        from odoo.addons.gz_mcp.models import gz_nfe_recebida
        fonte = inspect.getsource(
            gz_nfe_recebida.GzNfeRecebida._lancar_nfse)
        self.assertIn(
            "'tax_ids': [(5, 0, 0)]", fonte,
            "A linha tem de zerar impostos: as retenções entram "
            "como linhas negativas com o valor da prefeitura")


@tagged("post_install", "-at_install", "gz_mcp")
class TestRetencaoPccComposta(TransactionCase):
    """CSLL composta de 4,65% não pode somar com PIS e COFINS.

    Defeito de produção achado em 09/09/2026. Muitas prefeituras
    gravam no campo "CSLL" o valor COMPOSTO da CSRF — 4,65%, que é
    CSLL 1% + PIS 0,65% + COFINS 3% juntos. Algumas gravam ALÉM disso
    as parcelas nos campos próprios, e a rotina somava os quatro:
    PIS e COFINS desciam duas vezes.

    Os números destes testes são de notas REAIS da base, não
    inventados — é o que garante que a correção resolve o caso que
    aconteceu, e não uma versão idealizada dele.
    """

    def _nota(self, base, csll, pis=0.0, cofins=0.0, irrf=0.0):
        return self.env["gz.nfe.recebida"].sudo().create({
            "chave": "PCC".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
            "valor_total": base,
            "retencao_csll": csll,
            "retencao_pis": pis,
            "retencao_cofins": cofins,
            "retencao_irrf": irrf,
        })

    def test_composto_com_parcelas_nao_soma_duas_vezes(self):
        """FERRI nota 14: retinha 481,54 onde o certo é 269,78."""
        n = self._nota(5801.82, 269.78, 37.71, 174.05, 87.03)
        csll, pis, cofins, composto = n._gz_retencao_pcc()
        self.assertTrue(composto)
        self.assertAlmostEqual(csll, 269.78, places=2)
        self.assertEqual(pis, 0.0)
        self.assertEqual(cofins, 0.0)
        self.assertAlmostEqual(
            csll + pis + cofins, 269.78, places=2,
            msg="R$ 211,76 a menos no bolso do prestador")

    def test_csll_isolada_de_1_por_cento_soma_normal(self):
        """RESMED nota 18: CSLL de 1% mais as parcelas — está certo."""
        n = self._nota(5400.00, 54.00, 35.10, 162.00)
        csll, pis, cofins, composto = n._gz_retencao_pcc()
        self.assertFalse(composto)
        self.assertAlmostEqual(csll + pis + cofins, 251.10, places=2)

    def test_composto_sem_parcelas_passa_intacto(self):
        """ORTHOPHYSIO 285: só o composto, sem repetição."""
        n = self._nota(4300.00, 199.95)
        csll, pis, cofins, composto = n._gz_retencao_pcc()
        self.assertTrue(composto)
        self.assertAlmostEqual(csll, 199.95, places=2)

    def test_fora_das_faixas_nao_adivinha(self):
        """RESMED 14: CSLL de 0,01%. Erro do emitente — não chutar."""
        n = self._nota(5400.00, 0.54, 35.10, 162.00)
        csll, pis, cofins, composto = n._gz_retencao_pcc()
        self.assertFalse(composto)
        self.assertAlmostEqual(
            csll + pis + cofins, 197.64, places=2,
            msg="Fora das duas faixas, soma como veio e avisa — trocar "
                "um erro conhecido por um invisível seria pior")

    def test_sem_csll_nao_mexe_em_nada(self):
        """STICK 132: PIS e COFINS separados, sem CSLL."""
        n = self._nota(69000.00, 0.0, 448.50, 2070.00)
        csll, pis, cofins, composto = n._gz_retencao_pcc()
        self.assertFalse(composto)
        self.assertAlmostEqual(pis + cofins, 2518.50, places=2)

    def test_a_fatura_usa_a_mesma_fonte(self):
        """Prévia, chatter e fatura não podem divergir."""
        import inspect
        from odoo.addons.gz_mcp.models import gz_nfe_recebida
        fonte = inspect.getsource(
            gz_nfe_recebida.GzNfeRecebida._gz_linhas_retencao)
        self.assertIn(
            "_gz_retencao_pcc", fonte,
            "A fatura tem de resolver o composto, não somar os campos")
        # E o resumo do chatter, que é o que o operador lê.
        resumo = inspect.getsource(
            gz_nfe_recebida.GzNfeRecebida._gz_resumo_nfse)
        self.assertIn(
            "_gz_retencao_pcc", resumo,
            "Resumo que mostra PIS enquanto a fatura o ignora faz "
            "quem confere procurar um erro que não existe")


@tagged("post_install", "-at_install", "gz_mcp")
class TestChatterNaoQuebra(TransactionCase):
    """O resumo não quebra com texto de terceiro — 09/09/2026.

    `servico_descricao`, `emitente_nome` e `municipio_prestacao` vêm
    do XML da PREFEITURA. Um "&" ou "<" na descrição quebraria a
    mensagem — e mensagem quebrada no chatter NÃO dá erro: some. O
    lançamento fica sem o resumo que a conferência usa.
    """

    def test_ampersand_na_descricao_nao_quebra(self):
        nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "ESC".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse",
            "numero": "1",
            "valor_total": 100.0,
            "servico_descricao": "CONSULTA & EXAME <urgente>",
        })
        html = str(nota._gz_resumo_nfse())
        self.assertIn("&amp;", html, "O & tem de virar entidade")
        self.assertNotIn("<urgente>", html,
                         "Tag de terceiro não pode entrar crua")

    def test_o_resumo_continua_com_html_proprio(self):
        """Escapar não pode matar a formatação nossa."""
        nota = self.env["gz.nfe.recebida"].sudo().create({
            "chave": "FMT".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse", "numero": "2",
            "valor_total": 100.0,
        })
        html = str(nota._gz_resumo_nfse())
        self.assertIn("<b>", html, "O negrito do título é nosso")


@tagged("post_install", "-at_install", "gz_mcp")
class TestCicloLancamento(TransactionCase):
    """As sete ferramentas do ciclo do lançamento — 11/09/2026."""

    def setUp(self):
        super().setUp()
        self.tool = self.env["ai.tool"]
        self.journal = self.env["account.journal"].search(
            [("type", "=", "general"),
             ("company_id", "=", self.env.company.id)], limit=1)
        contas = self.env["account.account"].search(
            [("company_ids", "in", self.env.company.id)], limit=2)
        self.assertGreaterEqual(len(contas), 2)
        self.c1, self.c2 = contas[0], contas[1]
        self.move = self.env["account.move"].create({
            "journal_id": self.journal.id,
            "date": "2026-09-01",
            "line_ids": [
                (0, 0, {"account_id": self.c1.id, "debit": 100.0}),
                (0, 0, {"account_id": self.c2.id, "credit": 100.0}),
            ],
        })
        self.move.action_post()

    def test_rascunho_sem_token_nao_grava(self):
        r = self.tool._gz_move_rascunho({
            "move_id": self.move.id, "motivo": "Correção do saldo de abertura"})
        self.assertTrue(r["plano"])
        self.assertTrue(r["nada_foi_gravado"])
        self.assertEqual(self.move.state, "posted", "Plano não muda nada")

    def test_rascunho_com_token_mantem_o_numero(self):
        numero = self.move.name
        r = self.tool._gz_move_rascunho({
            "move_id": self.move.id, "motivo": "Correção do saldo de abertura"})
        r2 = self.tool._gz_move_rascunho({
            "move_id": self.move.id, "token": r["token"],
            "motivo": "Correção do saldo de abertura"})
        self.assertTrue(r2["aplicado"])
        self.assertEqual(self.move.state, "draft")
        self.assertEqual(self.move.name, numero,
                         "É o ponto: o número original fica")
        self.assertTrue(any("rascunho" in (m.body or "").lower()
                            for m in self.move.message_ids),
                        "O motivo vai para o chatter")

    def test_motivo_curto_e_recusado(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self.tool._gz_move_rascunho({"move_id": self.move.id,
                                         "motivo": "ok"})

    def test_editar_exige_rascunho(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError) as ctx:
            self.tool._gz_lancamento_editar({
                "move_id": self.move.id, "motivo": "Ajuste de valor do teste",
                "linhas": [{"account_id": self.c1.id, "debito": 50.0},
                           {"account_id": self.c2.id, "credito": 50.0}]})
        self.assertIn("rascunho", str(ctx.exception).lower())

    def test_editar_recusa_partida_desbalanceada(self):
        from odoo.exceptions import UserError
        self.move.button_draft()
        with self.assertRaises(UserError) as ctx:
            self.tool._gz_lancamento_editar({
                "move_id": self.move.id, "motivo": "Ajuste de valor do teste",
                "linhas": [{"account_id": self.c1.id, "debito": 50.0},
                           {"account_id": self.c2.id, "credito": 40.0}]})
        self.assertIn("não fecha", str(ctx.exception).lower())

    def test_apagar_recusa_quem_ja_foi_postado(self):
        """Número consumido — apagar abre buraco na sequência."""
        self.move.button_draft()
        r = self.tool._gz_move_apagar({
            "move_id": self.move.id, "motivo": "Lançamento em duplicidade"})
        self.assertFalse(r["plano"])
        self.assertTrue(any("consumido" in i for i in r["impedimentos"]))

    def test_cancelar_preserva_o_numero(self):
        numero = self.move.name
        r = self.tool._gz_move_cancelar({
            "move_id": self.move.id, "motivo": "Lançamento indevido, cancelar"})
        self.tool._gz_move_cancelar({
            "move_id": self.move.id, "token": r["token"],
            "motivo": "Lançamento indevido, cancelar"})
        self.assertEqual(self.move.state, "cancel")
        self.assertEqual(self.move.name, numero)

    def test_diario_criar_recusa_codigo_repetido(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self.tool._gz_diario_criar({
                "name": "Duplicado", "code": self.journal.code,
                "type": "general"})

    def test_diario_editar_nao_toca_no_tipo(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError) as ctx:
            self.tool._gz_diario_editar({"journal_id": self.journal.id,
                                         "type": "sale"})
        self.assertIn("editáveis", str(ctx.exception).lower())

    def test_diario_arquivar_nunca_apaga(self):
        j = self.tool._gz_diario_criar({
            "name": "Temporário", "code": "TMPX", "type": "general"})
        r = self.tool._gz_diario_arquivar({"journal_id": j["journal_id"]})
        self.assertTrue(r["aplicado"])
        self.assertTrue(
            self.env["account.journal"].with_context(
                active_test=False).browse(j["journal_id"]).exists(),
            "Arquivado, não apagado")


@tagged("post_install", "-at_install", "gz_mcp")
class TestDuplicataOfxSemFitid(TransactionCase):
    """Reimportar extrato não pode duplicar — 11/09/2026.

    O Santander gera o FITID como `agência + conta + CARIMBO DA
    EXPORTAÇÃO + sequência`. Reexportando o mesmo período às 11h12 em
    vez das 07h09, os catorze identificadores mudaram e nenhum batia
    com a base: o sistema anunciava "14 novas transações" quando treze
    eram as mesmas.

    Os números destes testes são do extrato real da GPR.
    """

    def setUp(self):
        super().setUp()
        self.tool = self.env["ai.tool"]
        self.journal = self.env["account.journal"].search(
            [("type", "=", "bank"),
             ("company_id", "=", self.env.company.id)], limit=1)
        if not self.journal:
            self.skipTest("sem diário bancário nesta empresa")

    def _linha(self, data, valor, ref="X", fitid=False):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.journal.id, "date": data,
            "payment_ref": ref, "amount": valor,
            "gz_fitid": fitid or False,
        })

    def _extrato(self, transacoes):
        return {"transacoes": [
            {"data": d, "valor": v, "descricao": r, "id_unico": f}
            for d, v, r, f in transacoes]}

    def test_fitid_diferente_ainda_detecta_duplicata(self):
        """O caso real: mesmo lançamento, FITID novo."""
        self._linha("2026-09-10", -1633.17, "PIX ENVIADO     ORTHOPHYSIO",
                    "3599110019248202609110709053")
        ext = self._extrato([
            ("2026-09-10", -1633.17, "Pix Enviado ORTHOPHYSIO",
             "3599110019248202609111112443")])
        dups = self.tool._gz_detectar_duplicadas(ext, self.journal.id)
        self.assertEqual(
            len(dups), 1,
            "O FITID muda a cada exportação; data e valor não")

    def test_descricao_diferente_nao_atrapalha(self):
        """MAIÚSCULA numa exportação, Título na outra."""
        self._linha("2026-09-10", -650.00, "PAGAMENTO DE BOLETO  ZAPT")
        ext = self._extrato([
            ("2026-09-10", -650.00, "Pagamento De Boleto Zapt", "novo")])
        self.assertEqual(
            len(self.tool._gz_detectar_duplicadas(ext, self.journal.id)), 1)

    def test_a_transacao_nova_passa(self):
        self._linha("2026-09-10", -650.00, "ZAPT")
        ext = self._extrato([
            ("2026-09-10", -650.00, "ZAPT", "a"),
            ("2026-09-11", 9820.00, "Pix Recebido", "b")])
        dups = self.tool._gz_detectar_duplicadas(ext, self.journal.id)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["indice"], 0,
                         "A de 11/09 é nova e tem de entrar")

    def test_duas_identicas_no_mesmo_dia(self):
        """Dois PIX de R$ 50 no mesmo dia são legítimos."""
        self._linha("2026-09-10", -50.00, "PIX A")
        ext = self._extrato([
            ("2026-09-10", -50.00, "PIX A", "a"),
            ("2026-09-10", -50.00, "PIX B", "b")])
        dups = self.tool._gz_detectar_duplicadas(ext, self.journal.id)
        self.assertEqual(
            len(dups), 1,
            "A base tem UMA; a segunda do arquivo é nova. Uma chave "
            "simples marcaria as duas e a segunda nunca entraria")

    def test_centavos_nao_erram_por_float(self):
        self._linha("2026-09-09", 0.05, "RENDIMENTO")
        ext = self._extrato([("2026-09-09", 0.05, "Rendimento", "x")])
        self.assertEqual(
            len(self.tool._gz_detectar_duplicadas(ext, self.journal.id)), 1)

    def test_sem_fitid_nenhum_funciona(self):
        """Bancos que não mandam FITID deixaram de ser um problema."""
        self._linha("2026-09-10", -100.00, "SEM FITID")
        ext = self._extrato([("2026-09-10", -100.00, "Sem fitid", None)])
        self.assertEqual(
            len(self.tool._gz_detectar_duplicadas(ext, self.journal.id)), 1)


@tagged("post_install", "-at_install", "gz_mcp")
class TestSinalParceiroPorNome(TransactionCase):
    """O nome na descrição identifica o parceiro — 11/09/2026.

    O sinal exigia `linha.partner_id`, que o OFX não traz: era
    preenchido só DEPOIS da conciliação. Na prática devolvia zero
    sempre, e os 15% de peso ficavam parados — o valor decidia quase
    sozinho, e dois títulos de mesmo valor eram indistinguíveis.

    Como os pagamentos são PIX no CNPJ, o banco escreve o nome do
    beneficiário. Descrições reais do extrato da GPR.
    """

    def setUp(self):
        super().setUp()
        self.tool = self.env["ai.tool"]

    def _par(self, descricao, nome_parceiro):
        parceiro = self.env["res.partner"].create({"name": nome_parceiro})
        aml = self.env["account.move.line"].new({"partner_id": parceiro.id})
        linha = self.env["account.bank.statement.line"].new(
            {"payment_ref": descricao})
        return self.tool._gz_sinal_parceiro(aml, linha)

    def test_orthophysio_uma_palavra_distintiva(self):
        s = self._par("PIX ENVIADO     ORTHOPHYSIO",
                      "ORTHOPHYSIO SERVICOS MEDICOS E FISIOTERAPIA LTDA")
        self.assertEqual(s, 0.75, "Uma palavra distintiva já identifica")

    def test_natalia_duas_palavras_vale_o_maximo(self):
        s = self._par("PIX ENVIADO     NATALIA A CUNHA SERVICOS",
                      "NATALIA A. CUNHA SERVICOS MEDICOS LTDA")
        self.assertEqual(s, 1.0)

    def test_parceiro_errado_da_zero(self):
        s = self._par("PIX ENVIADO     CONVSUL CONVENIOS ICARA L",
                      "ORTHOPHYSIO SERVICOS MEDICOS LTDA")
        self.assertEqual(s, 0.0, "Sem palavra em comum, não é ele")

    def test_palavras_genericas_nao_casam_sozinhas(self):
        """'SERVICOS MEDICOS' casaria com metade da base."""
        s = self._par("PIX ENVIADO     SERVICOS MEDICOS LTDA",
                      "OUTRO PRESTADOR SERVICOS MEDICOS LTDA")
        self.assertEqual(
            s, 0.0,
            "Um sinal que casa com todos não é sinal")

    def test_acento_e_caixa_nao_atrapalham(self):
        s = self._par("pagamento de boleto  nutricao sperling",
                      "ALICE VIEIRA SPERLING NUTRIÇÃO LTDA")
        self.assertGreater(s, 0.0)

    def test_parceiro_ja_identificado_continua_valendo(self):
        """Certeza vale mais que semelhança."""
        p = self.env["res.partner"].create({"name": "FORNECEDOR X"})
        aml = self.env["account.move.line"].new({"partner_id": p.id})
        linha = self.env["account.bank.statement.line"].new({
            "payment_ref": "NADA A VER", "partner_id": p.id})
        self.assertEqual(self.tool._gz_sinal_parceiro(aml, linha), 1.0)

    def test_os_pesos_somam_um(self):
        soma = sum(self.tool._GZ_PESOS.values())
        self.assertAlmostEqual(soma, 1.0, places=4)
        self.assertEqual(
            self.tool._GZ_PESOS["parceiro"], 0.30,
            "Parceiro é o segundo sinal, atrás só do valor")


@tagged("post_install", "-at_install", "gz_mcp")
class TestRetencaoConferidaNoLiquido(TransactionCase):
    """Só se lança o que a prefeitura REALMENTE reteve — 12/09/2026.

    A rotina somava todo campo preenchido. Mas a NFS-e INFORMA
    tributos que nem sempre retém: a Trentino trouxe PIS 5,78 e
    COFINS 26,60 com líquido IGUAL ao bruto — lançar descontaria
    R$ 32,38 que ninguém reteve.

    Todos os números vêm de notas reais da base.
    """

    def _nota(self, bruto, liquido, iss=0.0, irrf=0.0, csll=0.0,
              pis=0.0, cofins=0.0, inss=0.0, simples=False):
        return self.env["gz.nfe.recebida"].sudo().create({
            "chave": "RET".ljust(44, "0"),
            "company_id": self.env.company.id,
            "tipo_documento": "nfse", "numero": "1",
            "valor_total": bruto, "valor_liquido": liquido,
            "iss_valor": iss, "retencao_irrf": irrf,
            "retencao_csll": csll, "retencao_pis": pis,
            "retencao_cofins": cofins, "retencao_inss": inss,
            "prestador_simples": simples,
        })

    def test_trentino_informa_mas_nao_retem(self):
        """Líquido igual ao bruto: nada foi retido."""
        n = self._nota(350.00, 350.00, iss=14.00, pis=5.78,
                       cofins=26.60, simples=True)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertEqual(sum(efetiva.values()), 0.0,
                         "R$ 32,38 que ninguém reteve")
        self.assertIn("nada foi retido", (aviso or "").lower())

    def test_resmed_retem_irrf_e_csll(self):
        n = self._nota(5605.74, 5260.98, irrf=84.09, csll=260.67,
                       simples=True)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertAlmostEqual(efetiva["irrf"], 84.09, places=2)
        self.assertAlmostEqual(efetiva["csll"], 260.67, places=2)
        self.assertIsNone(aviso)
        self.assertAlmostEqual(sum(efetiva.values()), 344.76, places=2)

    def test_colix_o_iss_foi_retido(self):
        """Único caso em onze: a diferença é o ISS."""
        n = self._nota(82.69, 80.21, iss=2.48, simples=True)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertAlmostEqual(efetiva["iss"], 2.48, places=2)
        self.assertIsNone(aviso)

    def test_orthophysio_iss_existe_e_nao_e_retido(self):
        """O ISS é ônus do prestador, embutido no preço."""
        n = self._nota(4300.00, 4035.55, iss=129.00, irrf=64.50,
                       csll=199.95, simples=True)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertEqual(efetiva["iss"], 0.0,
                         "O líquido não desconta o ISS")
        self.assertAlmostEqual(sum(efetiva.values()), 264.45, places=2)

    def test_tabelionato_nao_fecha_e_nao_inventa(self):
        """21,77 que nenhuma combinação explica — emolumentos."""
        n = self._nota(100.34, 78.57, iss=3.93, simples=True)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertEqual(sum(efetiva.values()), 0.0,
                         "Não fechando, não inventa")
        self.assertIn("não explicam", (aviso or "").lower())

    def test_sem_liquido_avisa_que_nao_conferiu(self):
        n = self._nota(265.00, 0.0, iss=13.25, pis=1.72, cofins=7.95)
        efetiva, aviso = n._gz_retencao_efetiva()
        self.assertAlmostEqual(efetiva["pis"], 1.72, places=2)
        self.assertIn("sem conferência", (aviso or "").lower())

    def test_o_lancamento_usa_a_efetiva(self):
        import inspect
        from odoo.addons.gz_mcp.models import gz_nfe_recebida
        fonte = inspect.getsource(
            gz_nfe_recebida.GzNfeRecebida._gz_linhas_retencao)
        self.assertIn("_gz_retencao_efetiva", fonte)
        self.assertNotIn("self.retencao_irrf, 'irrf_retido_pj'", fonte)

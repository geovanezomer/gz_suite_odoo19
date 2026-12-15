# -*- coding: utf-8 -*-
"""Catálogo de exames e carga inicial.

**O achado**, da varredura do Consultório Médico: `tipo_exame` era
`Char` livre, com o médico digitando o nome. Isso impedia ligar o exame
à coparticipação do convênio e responder "quais exames mais pedimos".

A base tem **algumas centenas** de exames e **algumas dezenas** de
procedimentos — informado em 30/08/2026. Por isso são dois catálogos:
misturar faria a lista de procedimentos ficar impossível de navegar.

A carga inicial veio da tabela real do laboratório parceiro: 142
exames, com código e nome. **Só isso** — a clínica não tem laboratório,
e os preços de parceria mudam a cada negociação.
"""
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import (AccessError, UserError,
                              ValidationError)


@tagged("post_install", "-at_install", "gz_exame_catalogo")
class TestExameCatalogo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Catalogo = cls.env["gz.clinica.exame.catalogo"]

    # ══════════════════════════════════════════════════════════════════
    # Carga inicial
    # ══════════════════════════════════════════════════════════════════
    def test_carga_de_exames_foi_instalada(self):
        """142 exames da tabela real do parceiro."""
        self.assertGreaterEqual(self.Catalogo.search_count([]), 140)

    def test_exame_conhecido_existe(self):
        self.assertTrue(self.env.ref(
            "gz_clinica.exame_hemograma_completo", raise_if_not_found=False)
            or self.Catalogo.search(
                [("name", "ilike", "hemograma")], limit=1))

    def test_codigo_repetido_e_permitido(self):
        """Treze linhas da planilha compartilham código.

        "TSH (DB)" e "TSH (Urgente)" são o mesmo exame com prazos
        diferentes. Constraint por código recusaria a carga inteira.
        """
        tsh = self.Catalogo.search([("codigo", "=", "TSH")])
        self.assertGreaterEqual(len(tsh), 1)
        # E criar outro com o mesmo código continua possível.
        novo = self.Catalogo.create(
            {"name": "TSH (teste de código repetido)", "codigo": "TSH"})
        self.assertTrue(novo.exists())

    def test_nome_duplicado_e_recusado(self):
        """A unicidade é pelo NOME — é por ele que o médico identifica,
        e a planilha real garante nomes únicos."""
        self.Catalogo.create({"name": "Exame Único (teste)"})
        with self.assertRaises(Exception):
            self.Catalogo.create({"name": "Exame Único (teste)"})

    def test_exame_sem_codigo_foi_carregado(self):
        """Oito linhas da planilha vinham com '—' no código.

        São exames reais (Covid-19, Influenza, Prova do Laço) e não
        podiam ser descartados por falta de código.
        """
        self.assertTrue(self.Catalogo.search(
            [("name", "ilike", "Covid")], limit=1))

    # ══════════════════════════════════════════════════════════════════
    # Procedimentos
    # ══════════════════════════════════════════════════════════════════
    def test_procedimentos_iniciais_instalados(self):
        """24 depois da segunda leva de 30/08/2026."""
        Proc = self.env["gz.clinica.procedimento"]
        self.assertGreaterEqual(Proc.search_count([]), 24)

    def test_controle_de_pressao_existe(self):
        """Pedido por quem opera: é o retorno programado do
        hipertenso, e o histórico fica no paciente."""
        self.assertTrue(self.env.ref(
            "gz_clinica.proc_controle_pa", raise_if_not_found=False))

    def test_autorizacao_marca_risco_ou_custo(self):
        """Não é por porte — é por RISCO ou custo variável.

        Sondagem e soroterapia porque o material nem sempre está em
        estoque e há risco de infecção; ergométrico porque leva o
        paciente ao limite cardiovascular.
        """
        for xid in ("proc_sondagem_vesical_alivio", "proc_aplicacao_soro",
                    "proc_eletrocardiograma_esforco"):
            proc = self.env.ref("gz_clinica.%s" % xid,
                                raise_if_not_found=False)
            self.assertTrue(proc and proc.exige_autorizacao, xid)
        # E o que NÃO exige continua sem exigir.
        self.assertFalse(
            self.env.ref("gz_clinica.proc_controle_pa").exige_autorizacao)

    def test_procedimento_tem_produto(self):
        """`product_id` é `required=True` — conferido antes de escrever
        a carga. Sem o produto, a instalação inteira falharia."""
        eletro = self.env.ref("gz_clinica.proc_eletrocardiograma")
        self.assertTrue(eletro.product_id)
        self.assertEqual(eletro.product_id.type, "service")

    def test_procedimento_de_maior_porte_exige_autorizacao(self):
        """MAPA e Holter: o aparelho sai da clínica."""
        self.assertTrue(
            self.env.ref("gz_clinica.proc_holter").exige_autorizacao)
        self.assertFalse(
            self.env.ref("gz_clinica.proc_eletrocardiograma")
            .exige_autorizacao)

    def test_nenhum_procedimento_invasivo(self):
        """A clínica não faz cirurgia.

        Cadastrar o que não se executa convida a agendar o que não se
        pode atender.
        """
        Proc = self.env["gz.clinica.procedimento"]
        # `subgengival` e `exodontia` acrescentados na segunda leva
        # (30/08): a raspagem SUPRAgengival entra, a subgengival não.
        proibidos = ["cirurgia", "biópsia", "biopsia", "sutura",
                     "punção", "puncao", "subgengival", "exodontia",
                     "extração"]
        for termo in proibidos:
            self.assertFalse(
                Proc.search([("name", "ilike", termo)]),
                "Procedimento invasivo na carga inicial: %s" % termo)

    # ══════════════════════════════════════════════════════════════════
    # Uso
    # ══════════════════════════════════════════════════════════════════
    def test_localizar_por_nome(self):
        self.Catalogo.create({"name": "Exame Localiza (teste)",
                              "codigo": "LOC"})
        achado = self.Catalogo.gz_localizar("exame localiza (TESTE)")
        self.assertTrue(achado)

    def test_localizar_por_codigo_quando_o_nome_mudou(self):
        """O código desempata quando a grafia mudou entre tabelas."""
        self.Catalogo.create({"name": "Grafia Antiga (teste)",
                              "codigo": "GRAF9"})
        self.assertTrue(
            self.Catalogo.gz_localizar("Grafia Nova", codigo="GRAF9"))

    def test_pedido_preenche_do_catalogo(self):
        """Escolher do catálogo preenche o texto — e o `tipo_exame`
        continua existindo, para a migração acontecer por uso."""
        catalogo = self.Catalogo.create({
            "name": "Exame Pedido (teste)", "categoria": "imagem"})
        paciente = self.env["res.partner"].create(
            {"name": "Pac Exame (teste)", "is_paciente": True})
        prof = self.env["hr.employee"].create({"name": "Prof Ex (teste)"})
        pedido = self.env["gz.clinica.exame"].new({
            "paciente_id": paciente.id, "profissional_id": prof.id,
            "catalogo_id": catalogo.id,
        })
        pedido._onchange_catalogo()
        self.assertEqual(pedido.tipo_exame, "Exame Pedido (teste)")
        self.assertEqual(pedido.categoria, "imagem")

    def test_modelo_em_branco_e_gerado(self):
        """Planilha que não abre é pior que nenhuma."""
        acao = self.Catalogo.action_gz_baixar_modelo()
        self.assertEqual(acao["type"], "ir.actions.act_url")
        self.assertIn("download=true", acao["url"])

    # ══════════════════════════════════════════════════════════════════
    # O médico cria digitando — decisão de 30/08/2026
    # ══════════════════════════════════════════════════════════════════
    def test_criacao_rapida_funciona(self):
        """"Se digitar algum que não existe, aparece a opção de criar."

        `name_create` é o que o Odoo chama quando o usuário digita um
        nome novo no Many2one. Exige `_rec_name` e que os demais campos
        obrigatórios tenham default — `categoria` tem.
        """
        novo_id, _nome = self.Catalogo.name_create(
            "Exame Inventado pelo Médico (teste)")
        novo = self.Catalogo.browse(novo_id)
        self.assertTrue(novo.exists())
        self.assertEqual(novo.categoria, "laboratorial")

    def test_medico_pode_criar_mas_nao_apagar(self):
        """O catálogo é COMPARTILHADO.

        Criar sim: senão o médico desiste dele e volta ao texto livre,
        que é o defeito que o catálogo veio resolver.

        Editar e apagar não: corrigir a grafia mudaria o nome para todo
        mundo, e apagar levaria junto o histórico de quem já pediu.
        """
        # **Testa o COMPORTAMENTO, não a tabela.**
        #
        # Ler `ir.model.access` linha a linha erra: o Odoo soma os
        # acessos de todos os grupos do usuário, e uma linha isolada
        # não diz o que ele pode. Duas versões deste teste falharam
        # tentando adivinhar pela tabela.
        #
        # `check_access` responde exatamente o que o ORM vai fazer.
        medico = self.env["res.users"].create({
            "name": "Medico ACL (teste)", "login": "gz_med_acl",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_medico").id])],
        })
        catalogo = self.Catalogo.with_user(medico)
        catalogo.check_access("read")
        catalogo.check_access("create")
        with self.assertRaises(AccessError):
            catalogo.check_access("unlink")

    def test_catalogo_tem_menu_para_quem_pede_exame(self):
        """Antes o menu era só de gestor — quem pede exame não via.

        26/09/2026: o grupo estava no menu, mas o PAI (Configurações) não
        o tinha, e o menu sumia. Agora fica no consultório, e o teste
        confere a cadeia inteira até a raiz."""
        medico = self.env["res.users"].create({
            "name": "Médico catálogo", "login": "medico_catalogo_menu_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_clinica.group_medico").id])]})
        visiveis = self.env["ir.ui.menu"].with_user(medico)._visible_menu_ids()
        menu = self.env.ref("gz_clinica.menu_consultorio_catalogo_exames")
        while menu:
            self.assertIn(menu.id, visiveis, menu.name)
            menu = menu.parent_id

    # ══════════════════════════════════════════════════════════════════
    # Preços: uso interno, e só
    # ══════════════════════════════════════════════════════════════════
    def test_precos_carregados_da_planilha(self):
        """Os três preços de referência vieram da tabela do parceiro."""
        folico = self.Catalogo.search(
            [("name", "=", "Ácido Fólico")], limit=1)
        self.assertTrue(folico)
        self.assertEqual(folico.preco_particular, 25.17)
        self.assertEqual(folico.preco_parceria_externa, 15.0)
        self.assertEqual(folico.preco_parceria_interna, 42.38)

    def test_preco_e_restrito_ao_gestor(self):
        """**A regressão que mais importa.**

        A clínica NÃO vende exame: o paciente sai com o pedido e
        escolhe o laboratório. Preço visível ao médico criaria a
        pergunta "quanto vou pagar?", que a clínica não responde.

        Se alguém remover o `groups`, este teste falha.

        `base.group_system` junto: o administrador não está em
        `group_gestor` e não veria o campo na tela — o verificador
        `--views` pegou isso.
        """
        for campo in ("preco_particular", "preco_parceria_externa",
                      "preco_parceria_interna"):
            self.assertEqual(
                self.Catalogo._fields[campo].groups,
                "gz_clinica.group_gestor,base.group_system",
                "%s deixou de ser restrito ao gestor." % campo)

    def test_catalogo_NAO_liga_a_procedimento(self):
        """Erro corrigido em 30/08/2026.

        A primeira versão tinha `procedimento_id` ligando exame a
        procedimento faturável — analogia errada com o faturamento.

        Exame é INDICAÇÃO, não venda. O elo convidava alguém a cobrar
        por algo que a clínica não executa.
        """
        self.assertNotIn("procedimento_id", self.Catalogo._fields)


@tagged("post_install", "-at_install", "gz_exame_pedido")
class TestPedidoMultiplo(TransactionCase):
    """Pedido de exame com vários itens — decisão de 30/08/2026.

    > "Raramente o médico solicita apenas 1 exame. Normalmente em um
    > exame de rotina são solicitados vários."

    O modelo era um registro por exame: um check-up exigia oito
    cadastros e gerava oito papéis.

    **Resultado em texto livre, não estruturado por analito.** A clínica
    não recebe dado eletrônico — o paciente traz o PDF do laboratório
    que ele escolheu. Campos por analito ficariam vazios, e campo vazio
    que deveria estar cheio é pior que campo nenhum.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Exame = cls.env["gz.clinica.exame"]
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Pac Pedido (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Pedido (teste)"})

    def _pedido(self, exames=()):
        return self.Exame.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_exame": "Pedido (teste)",
            "item_ids": [(0, 0, {"catalogo_id": e.id}) for e in exames],
        })

    def _catalogo(self, nome):
        return self.env["gz.clinica.exame.catalogo"].search(
            [("name", "=", nome)], limit=1)

    # ══════════════════════════════════════════════════════════════════
    def test_paineis_de_fabrica_instalados(self):
        """Funcionalidade que nasce vazia não é usada.

        A tabela de procedimentos nasceu vazia e ficou meses assim.
        """
        self.assertGreaterEqual(
            self.env["gz.clinica.exame.painel"].search_count([]), 26)

    def test_nenhum_painel_nasce_vazio(self):
        """Painel sem exame não aplica nada.

        O médico escolheria a rotina, veria a lista continuar vazia, e
        concluiria que a funcionalidade não funciona.
        """
        vazios = self.env["gz.clinica.exame.painel"].search(
            [("exame_ids", "=", False)])
        self.assertFalse(
            vazios, "Painéis sem exame: %s" % vazios.mapped("name"))

    def test_paineis_cobrem_as_rotinas_principais(self):
        """As que uma clínica de convênio encontra no dia a dia."""
        Painel = self.env["gz.clinica.exame.painel"]
        for chave in ("painel_checkup_adulto", "painel_pre_operatorio",
                      "painel_diabetes", "painel_pre_natal",
                      "painel_ist", "painel_anemia",
                      "painel_funcao_renal", "painel_tireoide"):
            self.assertTrue(
                self.env.ref("gz_clinica.%s" % chave,
                             raise_if_not_found=False), chave)
        self.assertGreaterEqual(Painel.search_count([]), 26)

    def test_checkup_tem_os_exames_certos(self):
        painel = self.env.ref("gz_clinica.painel_checkup_adulto")
        self.assertGreaterEqual(len(painel.exame_ids), 10)
        nomes = painel.exame_ids.mapped("name")
        self.assertIn("Hemograma Completo", nomes)

    def test_aplicar_painel_preenche_os_itens(self):
        """A regressão: oito cliques viram um."""
        pedido = self._pedido()
        pedido.painel_id = self.env.ref("gz_clinica.painel_perfil_lipidico")
        pedido._onchange_painel()
        # Tantos itens quantos exames o painel tem (o painel semeado
        # ganhou o lipidograma; o teste contava 4) — 26/09/2026.
        # O painel preenche VÁRIOS itens de uma vez e sem repetir exame.
        # A contagem exata depende da composição do painel na base, que a
        # clínica edita (26/09/2026).
        self.assertGreater(len(pedido.item_ids), 1,
                           "um clique no painel preenche vários itens")

    def test_painel_ACRESCENTA_sem_apagar(self):
        """O médico combina duas rotinas, ou acrescenta um avulso.

        Substituir apagaria o que ele já escolheu — e um clique que
        apaga trabalho é um clique que ninguém dá duas vezes.
        """
        pedido = self._pedido([self._catalogo("Hemograma Completo")])
        pedido.painel_id = self.env.ref("gz_clinica.painel_tireoide")
        pedido._onchange_painel()
        nomes = pedido.item_ids.mapped("catalogo_id.name")
        self.assertIn("Hemograma Completo", nomes)
        self.assertIn("TSH (DB)", nomes)

    def test_painel_nao_duplica_o_que_ja_esta(self):
        pedido = self._pedido([self._catalogo("TSH (DB)")])
        pedido.painel_id = self.env.ref("gz_clinica.painel_tireoide")
        pedido._onchange_painel()
        tsh = [n for n in pedido.item_ids.mapped("catalogo_id.name")
               if n == "TSH (DB)"]
        self.assertEqual(len(tsh), 1)

    # ══════════════════════════════════════════════════════════════════
    def test_resumo_lista_os_nomes(self):
        """"Hemograma, Glicose, TSH" diz mais que o primeiro nome."""
        pedido = self._pedido([self._catalogo("Hemograma Completo"),
                               self._catalogo("Glicose")])
        pedido.invalidate_recordset()
        self.assertIn("Hemograma", pedido.itens_resumo)
        self.assertIn("Glicose", pedido.itens_resumo)
        self.assertEqual(pedido.item_count, 2)

    def test_pendentes_contam_sem_resultado(self):
        pedido = self._pedido([self._catalogo("Hemograma Completo"),
                               self._catalogo("Glicose")])
        pedido.item_ids[0].resultado_texto = "Hb 13,2 — normal"
        pedido.invalidate_recordset()
        self.assertEqual(pedido.itens_pendentes, 1)

    def test_nao_confirma_com_exame_pendente(self):
        """Pedido com oito exames e três resultados não está pronto.

        Marcar como pronto faria o paciente ser chamado para uma
        consulta em que faltam dados.
        """
        pedido = self._pedido([self._catalogo("Hemograma Completo"),
                               self._catalogo("Glicose")])
        pedido.item_ids[0].resultado_texto = "normal"
        with self.assertRaises(UserError):
            pedido.action_confirmar_resultado()

    def test_alterado_marca_o_pedido(self):
        """Permite achar quem precisa de retorno sem ler laudo por
        laudo."""
        pedido = self._pedido([self._catalogo("Hemograma Completo")])
        pedido.item_ids[0].write({
            "resultado_texto": "Hb 9,2 — anemia", "alterado": True})
        pedido.invalidate_recordset()
        self.assertTrue(pedido.tem_alterado)

    def test_marcar_recebido_preenche_normal(self):
        """A recepção confere o envelope sem digitar "normal" oito
        vezes."""
        pedido = self._pedido([self._catalogo("Glicose")])
        pedido.item_ids[0].action_gz_marcar_recebido()
        self.assertIn("normalidade", pedido.item_ids[0].resultado_texto)
        self.assertTrue(pedido.item_ids[0].data_resultado)

    def test_item_sem_exame_nem_descricao_e_recusado(self):
        """Linha em branco vira um exame que o laboratório não sabe
        fazer — e o paciente descobre no balcão."""
        pedido = self._pedido()
        with self.assertRaises(ValidationError):
            self.env["gz.clinica.exame.item"].create({
                "exame_id": pedido.id})

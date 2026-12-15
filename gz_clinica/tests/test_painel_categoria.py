# -*- coding: utf-8 -*-
"""Categorias dos painéis de exames (26/09/2026)."""
import importlib.util
import pathlib

from odoo.exceptions import AccessError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_painel_categoria")
class TestPainelCategoria(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Painel = cls.env["gz.clinica.exame.painel"]
        cls.Cat = cls.env["gz.clinica.exame.painel.categoria"]

        def usuario(login, grupo):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id,
                                      cls.env.ref(grupo).id])]})
        cls.medico = usuario("medico_painel_t", "gz_clinica.group_medico")
        cls.gestor = usuario("gestor_painel_t", "gz_clinica.group_gestor")

    def test_quinze_categorias_de_fabrica(self):
        for chave in ("rotina", "cardiometabolico", "infecto", "mental",
                      "dermato", "outras"):
            self.assertTrue(self.env.ref(
                "gz_clinica.painel_categoria_%s" % chave))

    def test_paineis_de_fabrica_classificados_e_sem_duplicar(self):
        dados = self.env["ir.model.data"].search([
            ("module", "=", "gz_clinica"),
            ("model", "=", "gz.clinica.exame.painel")])
        paineis = self.Painel.with_context(active_test=False).browse(
            dados.mapped("res_id")).exists()
        self.assertGreaterEqual(len(paineis), 46)
        nomes = paineis.mapped("name")
        self.assertEqual(len(nomes), len(set(nomes)), "painel duplicado")
        # Na produção um painel pode ter a categoria ajustada à mão; o que
        # não pode é um painel de fábrica sem categoria nenhuma.
        self.assertFalse(paineis.filtered(lambda p: not p.categoria_id))

    def test_busca_pela_categoria_na_requisicao(self):
        achados = self.Painel.name_search("Cardiometab")
        nomes = [n for _i, n in achados]
        self.assertIn("Acompanhamento de diabetes", nomes)

    def test_aplicar_painel_nao_repete_exame(self):
        paciente = self._gz_paciente("Paciente Painel")
        painel = self.env.ref("gz_clinica.painel_hipertensao")
        pedido = self.env["gz.clinica.exame"].new(
            {"paciente_id": paciente.id, "painel_id": painel.id})
        pedido._onchange_painel()
        # A aplicação limpa a escolha; escolher de novo e reaplicar.
        pedido.painel_id = painel
        pedido._onchange_painel()
        catalogos = pedido.item_ids.mapped("catalogo_id")
        self.assertEqual(len(catalogos), len(pedido.item_ids))
        self.assertEqual(set(catalogos.ids), set(painel.exame_ids.ids))

    def test_arquivar_painel_tira_da_lista(self):
        painel = self.env.ref("gz_clinica.painel_gota")
        painel.active = False
        self.assertNotIn(painel, self.Painel.search([]))
        painel.active = True
        self.assertIn(painel, self.Painel.search([]))

    def test_categoria_com_paineis_nao_se_apaga(self):
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.env.ref("gz_clinica.painel_categoria_renal").unlink()

    def test_so_o_gestor_mantem_categorias(self):
        with self.assertRaises(AccessError):
            self.Cat.with_user(self.medico).create({"name": "Nova do médico"})
        nova = self.Cat.with_user(self.gestor).create({"name": "Geriatria"})
        self.assertTrue(nova)
        # O médico escolhe categoria ao criar painel (leitura basta).
        painel = self.Painel.with_user(self.medico).create({
            "name": "Rotina do Dr. Teste", "categoria_id": nova.id})
        self.assertEqual(painel.categoria_id, nova)

    def test_migracao_so_preenche_o_vazio_e_repete_sem_efeito(self):
        arq = pathlib.Path(__file__).parents[1] / "migrations" / \
            "19.0.82.0.0" / "post-migrate.py"
        spec = importlib.util.spec_from_file_location("mig_painel", arq)
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        diabetes = self.env.ref("gz_clinica.painel_diabetes")
        tireoide = self.env.ref("gz_clinica.painel_tireoide")
        manual = self.env.ref("gz_clinica.painel_categoria_outras")
        diabetes.categoria_id = False          # vazio: a migração preenche
        tireoide.categoria_id = manual         # à mão: a migração respeita
        mig.migrate(self.env.cr, "19.0.81.9.0")
        mig.migrate(self.env.cr, "19.0.81.9.0")
        self.assertEqual(diabetes.categoria_id, self.env.ref(
            "gz_clinica.painel_categoria_cardiometabolico"))
        self.assertEqual(tireoide.categoria_id, manual)


@tagged("post_install", "-at_install", "gz_painel_categoria")
class TestPainelMelhorias(GzClinicaTestCase):
    """Especialidade primeiro, contagem de uso e exames sem preço."""

    def test_paineis_da_especialidade_vem_primeiro(self):
        endo = self.env.ref("gz_clinica.esp_endocrinologia")
        Painel = self.env["gz.clinica.exame.painel"]
        sem = Painel.name_search("", limit=200)
        com = Painel.with_context(gz_especialidade_id=endo.id).name_search(
            "", limit=200)
        self.assertEqual({i for i, _n in sem}, {i for i, _n in com},
                         "só a ORDEM muda; nenhum painel some")
        da_endo = set(Painel.search([("especialidade_id", "=", endo.id)]).ids)
        self.assertTrue(da_endo)
        primeiros = [i for i, _n in com[:len(da_endo)]]
        self.assertEqual(set(primeiros), da_endo)

    def test_contagem_de_uso(self):
        paciente = self._gz_paciente("Paciente Uso")
        painel = self.env.ref("gz_clinica.painel_gota")
        antes = painel.gz_uso_12m
        pedido = self.env["gz.clinica.exame"].new(
            {"paciente_id": paciente.id, "tipo_exame": "Painel",
             "painel_id": painel.id})
        pedido._onchange_painel()
        # Requisição ainda não salva: o Odoo guarda uma cópia provisória que
        # aponta para o painel real — compara-se pela ORIGEM (26/09/2026).
        usados = pedido.gz_paineis_usados_ids._origin
        self.assertIn(painel, usados)
        self.env["gz.clinica.exame"].create({
            "paciente_id": paciente.id, "tipo_exame": "Painel",
            "gz_paineis_usados_ids": [(6, 0, usados.ids)]})
        painel.invalidate_recordset(["gz_uso_12m", "gz_ultimo_uso"])
        self.assertEqual(painel.gz_uso_12m, antes + 1)
        self.assertTrue(painel.gz_ultimo_uso)

    def test_exame_sem_preco_desativado_nao_entra(self):
        prolactina = self.env.ref("gz_clinica.exame_prolactina")
        self.assertFalse(prolactina.active)
        painel = self.env.ref("gz_clinica.painel_fertilidade_feminina")
        paciente = self._gz_paciente("Paciente Fertilidade")
        pedido = self.env["gz.clinica.exame"].new(
            {"paciente_id": paciente.id, "painel_id": painel.id})
        pedido._onchange_painel()
        self.assertNotIn(prolactina, pedido.item_ids.mapped("catalogo_id"))
        # Ativado (depois de a clínica pôr o preço), entra sozinho.
        prolactina.write({"active": True, "preco_particular": 30.0})
        painel.invalidate_recordset(["exame_ids"])
        pedido2 = self.env["gz.clinica.exame"].new(
            {"paciente_id": paciente.id, "painel_id": painel.id})
        pedido2._onchange_painel()
        self.assertIn(prolactina, pedido2.item_ids.mapped("catalogo_id"))

    def test_paineis_gerais_ficam_sem_especialidade(self):
        for xid in ("painel_checkup_adulto", "painel_pre_operatorio"):
            self.assertFalse(self.env.ref("gz_clinica.%s" % xid).especialidade_id)


@tagged("post_install", "-at_install", "gz_painel_categoria")
class TestPaineisAmpliados(GzClinicaTestCase):
    """27/09/2026: 20 áreas clínicas, cada uma com pelo menos seis painéis."""

    def test_vinte_areas_com_seis_paineis(self):
        Painel = self.env["gz.clinica.exame.painel"]
        outras = self.env.ref("gz_clinica.painel_categoria_outras")
        areas = self.env["gz.clinica.exame.painel.categoria"].search([("id", "!=", outras.id)])
        self.assertGreaterEqual(len(areas), 20)
        for area in areas.filtered(lambda a: self.env["ir.model.data"].search_count(
                [("model", "=", a._name), ("res_id", "=", a.id), ("module", "=", "gz_clinica")])):
            self.assertGreaterEqual(
                Painel.search_count([("categoria_id", "=", area.id)]), 6, area.name)
        for xid in ("digestivo", "respiratorio", "ortopedia", "neurologia", "oncologia", "idoso"):
            self.assertTrue(self.env.ref("gz_clinica.painel_categoria_%s" % xid))

    def test_exames_novos_nascem_desativados_e_classificados(self):
        for xid in ("rx_torax", "espirometria", "triglicerideos", "cea"):
            exame = self.env.ref("gz_clinica.exame_%s" % xid)
            self.assertFalse(exame.active, xid)
        self.assertEqual(self.env.ref("gz_clinica.exame_rx_torax").categoria, "imagem")
        self.assertIn("ECG", self.env.ref("gz_clinica.exame_eletrocardiograma").sinonimos or "")

    def test_painel_novo_pede_os_exames_certos(self):
        asma = self.env.ref("gz_clinica.painel_asma")
        nomes = asma.with_context(active_test=False).exame_ids.mapped("name")
        self.assertIn("Espirometria com Broncodilatador", nomes)
        self.assertEqual(asma.categoria_id, self.env.ref("gz_clinica.painel_categoria_respiratorio"))
        self.assertEqual(asma.especialidade_id, self.env.ref("gz_clinica.esp_pneumologia"))

    def test_adocao_por_nome_nao_duplica(self):
        """Registro existente SEM identificador é adotado, não duplicado."""
        import importlib.util
        import os
        magnesio = self.env.ref("gz_clinica.exame_magnesio")
        self.env["ir.model.data"].search([("module", "=", "gz_clinica"),
                                          ("name", "=", "exame_magnesio")]).unlink()
        caminho = os.path.join(os.path.dirname(__file__), "..", "migrations",
                               "19.0.82.7.0", "pre-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_pre_82_7", caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        modulo.migrate(self.env.cr, "19.0.82.6.1")
        self.env.invalidate_all()
        self.assertEqual(self.env.ref("gz_clinica.exame_magnesio"), magnesio)

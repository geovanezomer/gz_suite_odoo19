# -*- coding: utf-8 -*-
"""Subcategoria, sinônimos e painéis no catálogo (26/09/2026)."""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_catalogo_organizacao")
class TestCatalogoOrganizacao(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Cat = cls.env["gz.clinica.exame.catalogo"]
        cls.glicada = cls.env.ref("gz_clinica.exame_hemoglobina_glicada_db")

        def usuario(login, grupo):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id,
                                      cls.env.ref(grupo).id])]})
        cls.medico = usuario("medico_catalogo_t", "gz_clinica.group_medico")
        cls.recepcao = usuario("recepcao_catalogo_t", "gz_clinica.group_recepcao")

    def test_busca_por_sinonimo_na_lista_suspensa(self):
        for termo in ("HbA1c", "A1C"):
            ids = [i for i, _n in self.Cat.name_search(termo)]
            self.assertIn(self.glicada.id, ids, termo)
        eas = self.env.ref("gz_clinica.exame_parcial_de_urina")
        self.assertIn(eas.id, [i for i, _n in self.Cat.name_search("EAS")])

    def test_busca_continua_por_nome_e_codigo(self):
        self.assertIn(self.glicada.id,
                      [i for i, _n in self.Cat.name_search("Glicada")])
        if self.glicada.codigo:
            self.assertIn(self.glicada.id, [
                i for i, _n in self.Cat.name_search(self.glicada.codigo)])

    def test_painel_e_exame_nos_dois_sentidos_sem_duplicar(self):
        painel = self.env.ref("gz_clinica.painel_diabetes")
        self.assertIn(painel, self.glicada.painel_ids)
        novo = self.env["gz.clinica.exame.painel"].create({
            "name": "Painel de teste do catálogo",
            "exame_ids": [(4, self.glicada.id)]})
        self.glicada.invalidate_recordset(["painel_ids"])
        self.assertIn(novo, self.glicada.painel_ids)
        # Pelo lado do exame também: tirar do painel.
        self.glicada.painel_ids = [(3, novo.id)]
        novo.invalidate_recordset(["exame_ids"])
        self.assertNotIn(self.glicada, novo.exame_ids)
        self.assertEqual(
            self.Cat.with_context(active_test=False).search_count(
                [("name", "=", self.glicada.name)]), 1, "exame duplicado")

    def test_classificacao_de_fabrica(self):
        esperado = {
            "exame_hemograma_completo": "exame_subcategoria_hematologia",
            "exame_tsh_db": "exame_subcategoria_hormonios",
            "exame_urocultura": "exame_subcategoria_microbiologia",
            "exame_psa_total": "exame_subcategoria_marcadores",
            "exame_tap": "exame_subcategoria_coagulacao",
        }
        for exame, sub in esperado.items():
            self.assertEqual(self.env.ref("gz_clinica.%s" % exame).subcategoria_id,
                             self.env.ref("gz_clinica.%s" % sub), exame)
        # Setor discutível: fica para classificação manual.
        self.assertFalse(self.env.ref("gz_clinica.exame_papanicolau").subcategoria_id)

    def test_classificacao_so_preenche_vazio(self):
        outros = self.env.ref("gz_clinica.exame_subcategoria_outros")
        tsh = self.env.ref("gz_clinica.exame_tsh_db")
        tsh.write({"subcategoria_id": outros.id, "sinonimos": "meu termo"})
        self.Cat._gz_classificar_catalogo()
        self.assertEqual(tsh.subcategoria_id, outros)
        self.assertEqual(tsh.sinonimos, "meu termo")

    def test_desativado_sai_das_selecoes_e_fica_no_historico(self):
        zinco = self.env.ref("gz_clinica.exame_zinco")
        zinco.active = False
        self.assertNotIn(zinco.id, [i for i, _n in self.Cat.name_search("Zinco")])
        self.assertTrue(zinco.exists())
        zinco.active = True

    def test_trocar_categoria_limpa_subcategoria_incompativel(self):
        exame = self.Cat.new({"name": "Novo", "categoria": "laboratorial",
                              "subcategoria_id": self.env.ref(
                                  "gz_clinica.exame_subcategoria_hematologia").id})
        exame.categoria = "imagem"
        exame._onchange_categoria_subcategoria()
        self.assertFalse(exame.subcategoria_id)

    def test_permissoes(self):
        Sub = self.env["gz.clinica.exame.subcategoria"]
        with self.assertRaises(AccessError):
            Sub.with_user(self.medico).create({"name": "Do médico"})
        # Recepção lê o catálogo e a subcategoria, sem enxergar painéis.
        exame = self.glicada.with_user(self.recepcao)
        self.assertTrue(exame.subcategoria_id.name)
        self.assertNotIn("painel_ids", exame.fields_get())


@tagged("post_install", "-at_install", "gz_catalogo_organizacao")
class TestPreparoEstruturado(GzClinicaTestCase):

    def _pedido(self, *xids):
        paciente = self._gz_paciente("Paciente Preparo")
        return self.env["gz.clinica.exame"].create({
            "paciente_id": paciente.id, "tipo_exame": "Exames",
            "item_ids": [(0, 0, {"catalogo_id": self.env.ref(
                "gz_clinica.%s" % x).id}) for x in xids]})

    def test_jejum_consolidado_e_o_maior(self):
        self.env.ref("gz_clinica.exame_glicose").jejum_horas = 8
        self.env.ref("gz_clinica.exame_lipidograma").jejum_horas = 12
        pedido = self._pedido("exame_glicose", "exame_lipidograma",
                              "exame_hemograma_completo")
        self.assertEqual(pedido.preparo_jejum_horas, 12)
        self.assertIn("Jejum de 12 horas", pedido.preparo_texto)
        self.assertNotIn("8 horas", pedido.preparo_texto)

    def test_orientacoes_e_manha(self):
        urina = self.env.ref("gz_clinica.exame_parcial_de_urina")
        urina.observacao = "primeira urina da manhã"
        self.env.ref("gz_clinica.exame_cortisol").coleta_manha = True
        pedido = self._pedido("exame_parcial_de_urina", "exame_cortisol")
        self.assertIn("Coleta pela manhã", pedido.preparo_texto)
        self.assertIn("Parcial de Urina: primeira urina da manhã",
                      pedido.preparo_texto)

    def test_sem_preparo_fica_vazio(self):
        for x in ("exame_hemograma_completo", "exame_vhs"):
            exame = self.env.ref("gz_clinica.%s" % x)
            exame.write({"jejum_horas": 0, "coleta_manha": False,
                         "observacao": False})
        pedido = self._pedido("exame_hemograma_completo", "exame_vhs")
        self.assertFalse(pedido.preparo_texto)

    def test_jejum_fora_da_faixa_e_recusado(self):
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.env.ref("gz_clinica.exame_glicose").jejum_horas = 30
                self.env.flush_all()

    def test_sinonimos_so_como_dica_na_escolha(self):
        glicada = self.env.ref("gz_clinica.exame_hemoglobina_glicada_db")
        self.assertEqual(glicada.display_name, glicada.name)
        com = glicada.with_context(gz_mostrar_sinonimos=True).display_name
        self.assertTrue(com.startswith(glicada.name + " · "))
        self.assertIn("HbA1c", com)


@tagged("post_install", "-at_install", "gz_catalogo_organizacao")
class TestSubcategoriasAmpliadas(GzClinicaTestCase):
    """27/09/2026: três subcategorias novas e as que tinham poucos exames."""

    def _sub(self, xid):
        return self.env.ref("gz_clinica.exame_subcategoria_%s" % xid)

    def _exame(self, xid):
        return self.env.ref("gz_clinica.exame_%s" % xid)

    def test_contagem_inclui_os_desativados(self):
        imagem = self._sub("imagem")
        self.assertGreater(imagem.exame_count, 0)
        self.assertLessEqual(imagem.exame_ativos, imagem.exame_count)

    def test_exames_de_urina_em_urinalise(self):
        for xid in ("proteina_urinaria_de_24h", "microalbuminuria_isolada",
                    "calcio_urinario_24h"):
            self.assertEqual(self._exame(xid).subcategoria_id, self._sub("urinalise"), xid)
        self.assertGreaterEqual(self._sub("urinalise").exame_count, 10)

    def test_funcionais_nas_subcategorias_novas(self):
        self.assertEqual(self._exame("eletrocardiograma").subcategoria_id, self._sub("cardiologicos"))
        self.assertEqual(self._exame("colonoscopia").subcategoria_id, self._sub("endoscopia"))
        self.assertEqual(self._exame("polissonografia").subcategoria_id, self._sub("neurofisiologia"))
        for xid in ("cardiologicos", "endoscopia", "neurofisiologia"):
            self.assertEqual(self._sub(xid).categoria, "outro")

    def test_mudanca_respeita_o_que_a_clinica_ajustou(self):
        import importlib.util
        import os
        ecg = self._exame("eletrocardiograma")
        ecg.subcategoria_id = self._sub("outros")
        # A clínica tinha mudado o ECG para "Imagem" à mão: fica lá.
        ecg.write({"categoria": "imagem", "subcategoria_id": self._sub("imagem").id})
        caminho = os.path.join(os.path.dirname(__file__), "..", "migrations",
                               "19.0.82.8.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_post_82_8", caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        modulo.migrate(self.env.cr, "19.0.82.7.0")
        self.env.invalidate_all()
        self.assertEqual(ecg.subcategoria_id, self._sub("imagem"))

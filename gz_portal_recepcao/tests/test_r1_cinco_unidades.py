# -*- coding: utf-8 -*-
"""As abas, nas CINCO unidades (regra 6 do projeto): cada recepcionista vê exatamente os pedidos da
unidade dela, em cada aba e em cada filtro, e nada das outras quatro."""
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao

#: aba (e filtro) → as chaves do cenário que aparecem nela
#: FR15 (dono, 26/10): o assinado SEM fotos ("documentos", "recepcao") é "Para conferir"; o
#: "Esperando" é só o que ainda não foi assinado (aqui: o termo recusado ou vencido)
ESPERADO = {
    ("conferir", None): ("conferir", "conferir_cadastro", "documentos", "recepcao"),
    ("conferir", "fotos"): ("documentos", "recepcao"),
    ("conferir", "prontos"): ("conferir", "conferir_cadastro"),
    ("esperando", None): ("reassinatura", "ligar"),
    ("esperando", "reassinatura"): ("reassinatura", "ligar"),
    ("esperando", "celular"): (),
    ("ligar", None): ("ligar",),
    ("resolvidos", None): ("resolvido",),
}
PEDIDOS = ("conferir", "conferir_cadastro", "documentos", "recepcao", "reassinatura", "crm",
           "ligar", "resolvido", "resolvido_velho", "cancelado_sem_envio")


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1CincoUnidades(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def test_cada_aba_nas_cinco_unidades(self):
        for empresa in self.unidades:
            self._entrar(self.recep[empresa.id])
            for (aba, filtro), chaves in ESPERADO.items():
                caminho = "%s?aba=%s" % (AREA, aba) + ("&filtro=%s" % filtro if filtro else "")
                html = self._get(caminho).text
                for outra in self.unidades:
                    for chave in PEDIDOS:
                        nome = self.dados[outra.id][chave].name
                        deve = outra == empresa and chave in chaves
                        with self.subTest(unidade=empresa.name, aba=aba, filtro=filtro,
                                          pedido=chave, de=outra.name):
                            if deve:
                                self.assertIn(nome, html)
                            else:
                                self.assertNotIn(nome, html)

    def test_contadores_das_abas(self):
        Consulta = self.env["gz.recepcao.consulta"]
        for empresa in self.unidades:
            with self.subTest(unidade=empresa.name):
                self.assertEqual(Consulta._gz_contadores(empresa),
                                 {"conferir": 4, "esperando": 2, "ligar": 1, "resolvidos": 1})

    def test_busca_so_na_unidade_escolhida(self):
        for empresa in self.unidades:
            outra = self.unidades[(list(self.unidades).index(empresa) + 1) % 5]
            proprio = self.dados[empresa.id]["titular"]
            alheio = self.dados[outra.id]["titular"]
            self._entrar(self.recep[empresa.id])
            with self.subTest(unidade=empresa.name, busca="nome"):
                html = self._post(AREA + "/buscar", {"q": proprio.name}).text
                self.assertIn(proprio.name, html)
                self.assertIn("Associado ativo", html)
            with self.subTest(unidade=empresa.name, busca="nome de outra unidade"):
                html = self._post(AREA + "/buscar", {"q": alheio.name}).text
                self.assertNotIn(alheio.name, html[html.find('class="gz-resultados"'):])
                self.assertIn("Não encontramos ninguém", html)
            with self.subTest(unidade=empresa.name, busca="CPF de outra unidade"):
                html = self._post(AREA + "/buscar", {"q": alheio.vat}).text
                self.assertIn("Não encontramos ninguém", html)
            with self.subTest(unidade=empresa.name, busca="UC"):
                uc = self.dados[empresa.id]["vinculo"].numero_identificacao
                # Q9 (obra 2811): a UC de UMA família só vai direto à ficha dela (da unidade)
                resposta = self._post(AREA + "/buscar", {"q": uc})
                self.assertEqual(resposta.status_code, 303)
                html = self.url_open(resposta.headers["Location"]).text
                self.assertIn(proprio.name, html)

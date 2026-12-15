# -*- coding: utf-8 -*-
"""Onda 3, Tempo 3 — 3a (O3T3A, 25/11/2026): o "Editar contrato" com o D2 LIGADO.

"Facilitar a vida da recepcionista" (dono, 24/11 19:09): endereço sem trocar a UC, sexo e a GRAFIA
do nome (só acentos, maiúsculas/minúsculas e espaços — decisão (b)) mudam na hora, SEM termo e sem
pedido, com o registro do antes e depois (o evento "correcao" do contrato e a nota na ficha do
titular). O registro de acessos diz `editou_contrato` / "dado livre" e a recepção volta à ficha da
família com "Dados atualizados, sem termo". O MISTO: o livre vale na hora e o resto vai para a
assinatura como antes (o aditivo sem as linhas livres). A filiação do dependente continua
assinando (decisão (a)).

Cada caso da FOTOGRAFIA (`test_o3_fotografia`) que muda de propósito tem o seu teste aqui:
`so_numero_da_casa` → `test_endereco_muda_sem_termo_com_registro`; `endereco_bairro_e_complemento`
→ `test_bairro_e_complemento_mudam_sem_termo`; `so_sexo_do_titular` → `test_sexo_muda_sem_termo`;
`sem_email_com_motivo` → `test_sem_email_com_motivo_muda_sem_termo`; `misto_tudo_junto` →
`test_misto_tudo_junto_o_endereco_sai_do_aditivo`; os casos novos de grafia →
`test_grafia_do_nome_*`.

Falham no o2_integra (D2 desligado): lá o endereço gerava aditivo e pedido.
Rodar: --test-tags gz_o3t3a"""
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from odoo.addons.gz_portal_recepcao.models.ator import Ator
from .comum import AREA
from .comum_r4 import UC_NOVA, _R4


@tagged("post_install", "-at_install", "gz_o3t3a", "gz_portal_recepcao")
class TestO3T3ABalcao(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.vinculo = self._contrato_aprovado().titular_vinculo_id
        self.titular = self.vinculo.paciente_id
        familia = self._familia(self.vinculo)
        self.lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.lia and self.davi, "cenário: Lia e Davi na família")

    # ── ajudantes ──────────────────────────────────────────────────────
    def _posicao(self, dep):
        return [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(self.vinculo)[
            "dependentes"]].index(dep.id)

    def _pedidos(self):
        return self.env["gz.clinica.adesao"].sudo().search_count(
            [("titular_vinculo_id", "=", self.vinculo.id)])

    def _correcoes(self):
        return self.env["gz.clinica.vinculo.evento"].sudo().search(
            [("vinculo_id", "=", self.vinculo.id), ("tipo", "=", "correcao")])

    def _ultimo_log(self):
        return self.env["gz.recepcao.log"].sudo().search(
            [("ato", "=", "editou_contrato")], order="id desc", limit=1)

    def _so_livre(self, **mudar):
        """Revisar → salvar pela página um Editar SÓ com dado livre: a revisão diz "sem termo" e
        oferece só "Salvar os dados"; salvar volta à ficha da família com o aviso, sem pedido nem
        termo, com o evento "correcao" e o registro "dado livre". Devolve o evento."""
        antes = self._pedidos()
        _h, revisao, confirmacao = self._editar(self.vinculo, **mudar)
        for esperado in ("Muda agora, sem termo", "Salvar os dados",
                         "Nada vai para o titular assinar"):
            self.assertIn(esperado, revisao.text)
        for fora in ("Termo aditivo", "Como o titular vai assinar?",
                     "Enviar para o celular do titular"):
            self.assertNotIn(fora, revisao.text)
        self.assertIsNotNone(confirmacao, "a revisão traz o formulário que salva")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        destino = confirmacao.headers.get("Location", "")
        self.assertIn("%s/familia/%d" % (AREA, self.vinculo.id), destino)
        self.assertIn("feito=dados_livres", destino)
        self.assertEqual(self._pedidos(), antes, "só dado livre: nenhum pedido")
        self.assertFalse(self.env["gz.contrato"].sudo().search_count(
            [("vinculo_id", "=", self.vinculo.id), ("efeito", "=", "aditivo")]),
            "nenhum termo aditivo")
        log = self._ultimo_log()
        self.assertEqual((log.campo, log.pedido_id.id), ("dado livre", False))
        self.assertIn("Dados atualizados, sem termo", self.url_open(destino).text)
        evento = self._correcoes()
        self.assertEqual(len(evento), 1, "um registro do antes e depois")
        self.assertIn("Sem termo (D2)", evento.motivo)
        self.assertTrue(self.titular.message_ids.filtered(
            lambda m: "atualizados sem termo" in (m.body or "")), "a nota na ficha do titular")
        self.titular.invalidate_recordset()
        return evento

    def _campos(self, evento):
        return {m["campo"]: (m["antes"], m["depois"]) for m in evento.gz_mudancas}

    # ── os casos da fotografia que mudam de propósito ──────────────────
    def test_endereco_muda_sem_termo_com_registro(self):
        """`so_numero_da_casa`: o número da casa (o endereço) — no antigo, termo aditivo."""
        evento = self._so_livre(numero="999")
        self.assertEqual(self.titular.street, "Rua das Flores, 999")
        self.assertEqual(self._campos(evento),
                         {"street": ("Rua das Flores, 120", "Rua das Flores, 999")})
        self.assertEqual(evento.gz_mudancas[0]["paciente_id"], self.titular.id)

    def test_bairro_e_complemento_mudam_sem_termo(self):
        """`endereco_bairro_e_complemento`."""
        evento = self._so_livre(bairro="Vila Nova", complemento="Casa 2")
        self.assertEqual(self.titular.street2, "Casa 2 · Vila Nova")
        self.assertEqual(self._campos(evento), {"street2": ("Centro", "Casa 2 · Vila Nova")})

    def test_sexo_muda_sem_termo(self):
        """`so_sexo_do_titular`."""
        evento = self._so_livre(sexo="F")
        self.assertEqual(self.titular.sexo, "F")
        self.assertEqual(self._campos(evento), {"sexo": ("M", "F")})

    def test_sem_email_com_motivo_muda_sem_termo(self):
        """`sem_email_com_motivo`: o titular sem e-mail, com o motivo, muda o número da casa."""
        self.titular.sudo().with_context(gz_contato_troca=marca_do_servidor()).write(
            {"email": False})
        self._so_livre(numero="121", motivo_email="Não usa e-mail")
        self.assertEqual(self.titular.street, "Rua das Flores, 121")

    def test_grafia_do_nome_do_titular_sem_termo(self):
        """Caso novo `grafia_do_nome_do_titular`: só maiúsculas e acento."""
        # a validação do titular (a do autoatendimento) põe as iniciais em maiúscula: sobra o acento
        evento = self._so_livre(nome="CARLOS PEREIRA DÍAS")
        self.assertEqual(self.titular.name, "Carlos Pereira Días")
        self.assertEqual(self._campos(evento),
                         {"name": ("Carlos Pereira Dias", "Carlos Pereira Días")})

    def test_grafia_do_nome_da_dependente_sem_termo(self):
        """Caso novo `grafia_do_nome_da_lia`."""
        evento = self._so_livre(ex={self._posicao(self.lia): {"nome": "LIA PEREIRA DIAS"}})
        self.assertEqual(self.lia.paciente_id.name, "LIA PEREIRA DIAS")
        self.assertEqual(evento.gz_mudancas, [{
            "paciente_id": self.lia.paciente_id.id, "campo": "name",
            "antes": "Lia Pereira Dias", "depois": "LIA PEREIRA DIAS"}])

    def test_nome_abreviado_continua_no_aditivo(self):
        """Caso novo `lia_nome_abreviado` (decisão (b)): abreviar não é grafia — assina."""
        _h, revisao, _c = self._editar(self.vinculo, confirmar=False,
                                       ex={self._posicao(self.lia): {"nome": "Lia P. Dias"}})
        self.assertIn("Termo aditivo", revisao.text)
        self.assertNotIn("Muda agora, sem termo", revisao.text)

    def test_filiacao_continua_assinando(self):
        """Decisão (a): a filiação do dependente está no termo (`lia_filiacao`, igual)."""
        _h, revisao, _c = self._editar(
            self.vinculo, confirmar=False,
            ex={self._posicao(self.lia): {"nome_mae": "Rosa Maria Pereira Dias"}})
        self.assertIn("Termo aditivo", revisao.text)
        self.assertNotIn("Muda agora, sem termo", revisao.text)
        self.assertFalse(self._correcoes())

    # ── o misto ────────────────────────────────────────────────────────
    def test_misto_livre_na_hora_e_o_resto_na_assinatura(self):
        """Endereço + nome da Lia (que não é grafia): o endereço grava ao salvar; o nome vai ao
        aditivo (sem a linha do endereço), que a pessoa assina como antes."""
        _h, revisao, confirmacao = self._editar(
            self.vinculo, numero="999",
            ex={self._posicao(self.lia): {"nome": "Lia Pereira Dias Souza"}})
        for esperado in ("Termo aditivo", "Muda agora, sem termo", "Como o titular vai assinar?"):
            self.assertIn(esperado, revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        self.assertIn("/contrato/", confirmacao.headers.get("Location", ""))
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.street, "Rua das Flores, 999", "o livre vale na hora")
        self.assertEqual(self.lia.paciente_id.name, "Lia Pereira Dias", "o nome: na assinatura")
        pedido = self._pedido_do_vinculo(self.vinculo)
        self.assertTrue(pedido.gz_rc_aditivo)
        aditivo = pedido._gz_termo_para_assinar()
        self.assertEqual(aditivo.gz_aditivo_dados.get("titular") or {}, {},
                         "o endereço não entra no aditivo")
        self.assertEqual(aditivo.gz_aditivo_dados["dependentes"],
                         {str(self.lia.id): {"name": "Lia Pereira Dias Souza"}})
        self.assertEqual(aditivo.gz_aditivo_dados["rotulos"], ["Lia: nome"])
        self.assertEqual([linha["rotulo"] for linha in aditivo.gz_aditivo_resumo], ["Nome"])
        self.assertEqual(self._ultimo_log().campo, "aditivo + dado livre")
        self.assertEqual(len(self._correcoes()), 1)
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.lia.paciente_id.invalidate_recordset()
        self.titular.invalidate_recordset()
        self.assertEqual(aditivo.efeito_estado, "executado", aditivo.efeito_mensagem)
        self.assertEqual(self.lia.paciente_id.name, "Lia Pereira Dias Souza")
        self.assertEqual(self.titular.street, "Rua das Flores, 999")

    def test_misto_tudo_junto_o_endereco_sai_do_aditivo(self):
        """`misto_tudo_junto`: a revisão separa o endereço (sem termo) do aditivo (UC e nome)."""
        Editar = self.env["gz.recepcao.editar"].with_user(self.recep)
        form = Editar._gz_form(self.vinculo)
        titular = dict({c: str(v or "") for c, v in form["titular"].items()},
                       numero="999", uc=UC_NOVA)
        existentes = [dict({c: str(d.get(c) or "") for c in (
            "nome", "data_nascimento", "cpf", "nome_mae", "nome_pai", "sai")}, vid=str(d["vid"]))
            for d in form["dependentes"]]
        existentes[self._posicao(self.lia)]["nome"] = "Lia Pereira Dias Souza"
        existentes[self._posicao(self.davi)]["sai"] = "mudou"
        novos = [{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
                  "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
                  "nome_pai": "Não declarado"}]
        previa = Editar._gz_previa(self.vinculo, self.unidade, titular, existentes, novos, None)
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["sem_termo"], [{"quem": "Titular", "rotulo": "Endereço",
                                                "antes": "Rua das Flores, 120",
                                                "depois": "Rua das Flores, 999"}])
        self.assertEqual([linha["rotulo"] for linha in previa["resumo_aditivo"]],
                         ["UC (conta de luz)", "Nome"])
        self.assertEqual(previa["termos"][0], "Termo aditivo (correção de dados e troca de UC)")

    # ── atômico e idempotente ──────────────────────────────────────────
    def _salvar(self, codigo, numero="999", lia=None):
        Editar = self.env["gz.recepcao.editar"]
        form = Editar._gz_form(self.vinculo)
        titular = dict(form["titular"], numero=numero)
        existentes = []
        if lia:
            existentes = [dict({c: d.get(c) or "" for c in (
                "nome", "data_nascimento", "cpf", "nome_mae", "nome_pai")}, vid=d["vid"], sai="")
                for d in form["dependentes"]]
            existentes[self._posicao(self.lia)]["nome"] = lia
        return Editar.with_user(self.recep).sudo()._gz_salvar(
            Ator(self.recep, self.unidade, self.unidade), self.vinculo, Editar._gz_versao(
                self.vinculo), titular, existentes, [], None, codigo)

    def test_falha_depois_desfaz_o_dado_livre(self):
        """O misto que falha depois (titular sem celular, sem o papel) não deixa o dado livre
        gravado pela metade: o savepoint do Editar desfaz tudo."""
        self.titular.sudo().with_context(gz_contato_troca=marca_do_servidor()).write(
            {"phone": False})
        resultado = self._salvar("codigo-o3t3a-falha-00001", lia="Lia Pereira Dias Souza")
        self.assertFalse(resultado["ok"])
        self.assertIn("sem celular", resultado["erro"])
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.street, "Rua das Flores, 120")
        self.assertFalse(self._correcoes())

    def test_clique_repetido_nao_grava_duas_vezes(self):
        primeiro = self._salvar("codigo-o3t3a-duas-000001")
        self.assertEqual((primeiro["ok"], primeiro["repetido"], bool(primeiro["pedido"]),
                          primeiro["livre"]), (True, False, False, True))
        segundo = self._salvar("codigo-o3t3a-duas-000001")
        self.assertEqual((segundo["ok"], segundo["repetido"], bool(segundo["pedido"])),
                         (True, True, False))
        self.assertEqual(len(self._correcoes()), 1)

    def test_so_livre_com_aditivo_em_assinatura_espera_esse_pedido(self):
        """O aditivo de antes ainda em assinatura gravaria por cima: o só livre pede para resolver
        esse pedido primeiro (como o Editar sempre pediu)."""
        _h, _r, confirmacao = self._editar(
            self.vinculo, ex={self._posicao(self.lia): {"nome": "Lia Pereira Dias Souza"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        resultado = self._salvar("codigo-o3t3a-aberto-0001")
        self.assertFalse(resultado["ok"])
        self.assertIn("Já existe um pedido em andamento", resultado["erro"])
        self.assertFalse(self._correcoes())

# -*- coding: utf-8 -*-
"""Acesso do paciente pelo app: autenticação e limites.

O que estes testes protegem é sobretudo o que a API **não** faz.

Endpoint público que atende paciente é superfície de ataque: qualquer
falha vira acesso a prontuário. Por isso vários testes aqui verificam
recusa, não sucesso — token de outro paciente, consulta alheia, estado
errado, código expirado.

A resposta neutra
-----------------
`solicitar_codigo` responde igual para CPF existente e inexistente. Sem
isso, o endpoint vira verificador de cadastro: quem quisesse saber se
alguém é paciente da clínica descobriria testando CPFs — e isso é dado
de saúde.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessDenied, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_app")
class TestAcessoPaciente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Acesso = cls.env["gz.clinica.paciente.acesso"]
        cls.nascimento = fields.Date.to_date("1985-03-15")
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente App",
            "is_paciente": True,
            "vat": "529.982.247-25",
            "data_nascimento": cls.nascimento,
            "phone": "48999990000",
        })

    # ── Identificação ─────────────────────────────────────────────────

    def test_localiza_por_cpf_e_nascimento(self):
        """Os dois juntos, nunca só o CPF: CPF vaza com frequência."""
        achado = self.Acesso._gz_localizar("52998224725", self.nascimento)
        self.assertEqual(achado, self.paciente)

    def test_cpf_formatado_tambem_localiza(self):
        """O l10n_br grava formatado; o app manda só dígitos."""
        self.assertEqual(
            self.Acesso._gz_localizar("529.982.247-25", self.nascimento),
            self.paciente)

    def test_nascimento_errado_nao_localiza(self):
        self.assertIsNone(self.Acesso._gz_localizar(
            "52998224725", fields.Date.to_date("1990-01-01")))

    def test_cpf_invalido_nao_localiza(self):
        self.assertIsNone(self.Acesso._gz_localizar("123", self.nascimento))

    def test_cadastro_duplicado_nega_acesso(self):
        """Dois pacientes com mesmo CPF e nascimento é cadastro
        duplicado. Devolver um ao acaso daria acesso ao prontuário
        errado — negar é o único comportamento seguro."""
        # A duplicata é criada por SQL direto, contornando a validação.
        #
        # Parece trapaça e não é: o cadastro impede duplicar CPF, e essa
        # regra está certa. Mas duplicata EXISTE em base real — importação
        # antiga, cadastro feito antes da validação, correção manual no
        # banco. O que este teste verifica é o comportamento do acesso
        # quando ela existe: negar, em vez de devolver um dos dois ao
        # acaso e dar acesso ao prontuário errado.
        #
        # Criar pelo ORM seria impossível; desligar a validação para o
        # teste esconderia que ela existe. O SQL deixa as duas coisas
        # visíveis.
        duplicado = self.env["res.partner"].create({
            "name": "Duplicado", "is_paciente": True,
            "data_nascimento": self.nascimento,
        })
        self.env.cr.execute(
            "UPDATE res_partner SET vat = %s WHERE id = %s",
            ("529.982.247-25", duplicado.id))
        duplicado.invalidate_recordset()
        self.assertIsNone(
            self.Acesso._gz_localizar("52998224725", self.nascimento))

    # ── Resposta neutra ───────────────────────────────────────────────

    def test_resposta_igual_para_cpf_inexistente(self):
        """Diferenciar transformaria o endpoint num verificador de
        cadastro."""
        existente = self.Acesso.gz_solicitar_codigo(
            "52998224725", self.nascimento)
        inexistente = self.Acesso.gz_solicitar_codigo(
            "11144477735", self.nascimento)
        self.assertEqual(existente["mensagem"], inexistente["mensagem"])
        self.assertTrue(existente["ok"] and inexistente["ok"])

    def test_paciente_sem_telefone_resposta_neutra(self):
        """Informar 'sem telefone' diria que o CPF existe."""
        # CPF diferente do usado por outros testes da suíte: o
        # cadastro de paciente recusa duplicata, e reaproveitar o
        # mesmo número fazia a fixture morrer na validação — que estava
        # certa.
        sem_fone = self.env["res.partner"].create({
            "name": "Sem telefone", "is_paciente": True,
            "vat": "390.533.447-05",
            "data_nascimento": fields.Date.to_date("1990-05-20"),
        })
        r = self.Acesso.gz_solicitar_codigo(
            "39053344705", sem_fone.data_nascimento)
        self.assertTrue(r["ok"])

    # ── Código e token ────────────────────────────────────────────────

    def _com_codigo(self):
        self.Acesso.gz_solicitar_codigo("52998224725", self.nascimento)
        return self.Acesso.sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)

    def test_codigo_valido_devolve_token(self):
        acesso = self._com_codigo()
        dados = self.Acesso.gz_validar_codigo(
            "52998224725", self.nascimento, acesso.codigo)
        self.assertTrue(dados["token"])
        self.assertEqual(dados["paciente"], self.paciente.name)

    def test_codigo_errado_recusa(self):
        self._com_codigo()
        with self.assertRaises(AccessDenied):
            self.Acesso.gz_validar_codigo(
                "52998224725", self.nascimento, "000000")

    def test_codigo_expirado_recusa(self):
        acesso = self._com_codigo()
        codigo = acesso.codigo
        acesso.codigo_validade = fields.Datetime.subtract(
            fields.Datetime.now(), minutes=1)
        with self.assertRaises(UserError):
            self.Acesso.gz_validar_codigo(
                "52998224725", self.nascimento, codigo)

    def test_tentativas_bloqueiam_o_codigo(self):
        """Seis dígitos com três tentativas: 3 em 1.000.000 por ciclo, e
        cada ciclo novo exige outro envio ao telefone do paciente."""
        acesso = self._com_codigo()
        codigo_certo = acesso.codigo

        # _gz_conferir e não gz_validar_codigo dentro do laço.
        #
        # O assertRaises do Odoo envolve o bloco num SAVEPOINT que sofre
        # rollback quando a exceção é levantada — está no common.py:
        #
        #   "the savepoint gets rolled back when `yield` raises
        #    `exception`"
        #
        # Isso desfaz o incremento do contador, e o teste media zero
        # tentativas por mais que o produto contasse certo. O
        # comportamento é do framework de teste; em produção cada
        # requisição tem transação própria e o valor persiste.
        #
        # Chamando o método que DEVOLVE o erro em vez do que levanta,
        # não há exceção, não há savepoint, e o contador é observável.
        for esperado in (1, 2, 3):
            r = self.Acesso._gz_conferir(
                "52998224725", self.nascimento, "000000")
            self.assertEqual(r.get("erro"), "codigo_invalido")
            self.assertEqual(
                acesso.codigo_tentativas, esperado,
                "o contador de tentativas não está persistindo — o "
                "limite de %s nunca se aplicaria" % 3)
        # Esgotadas as 3, nem o código CERTO passa: gz_validar_codigo
        # apaga o código e recusa antes de conferir.
        #
        # UserError e não a tupla (UserError, AccessDenied): a segunda
        # herda da primeira no Odoo 19, e a forma com tupla produz
        # "issubclass() arg 1 must be a class" quando a exceção sobe de
        # savepoint aninhado.
        with self.assertRaises(UserError):
            self.Acesso.gz_validar_codigo(
                "52998224725", self.nascimento, codigo_certo)

    # ── Uso do token ──────────────────────────────────────────────────

    def _token(self):
        acesso = self._com_codigo()
        return self.Acesso.gz_validar_codigo(
            "52998224725", self.nascimento, acesso.codigo)["token"]

    def test_token_resolve_o_paciente(self):
        self.assertEqual(
            self.Acesso.gz_paciente_do_token(self._token()), self.paciente)

    def test_token_invalido_devolve_none(self):
        """None e não exceção: token expirado de app desatualizado
        viraria traceback no log a cada requisição."""
        self.assertIsNone(self.Acesso.gz_paciente_do_token("inventado"))
        self.assertIsNone(self.Acesso.gz_paciente_do_token(""))

    def test_token_expirado_nao_vale(self):
        """A validade vive na SESSÃO, não no acesso.

        A primeira versão deste teste expirava acesso.validade e
        esperava que o token deixasse de valer. Depois da migração para
        sessões por dispositivo, esse campo não decide mais nada — e o
        teste falhava sobre a suposição errada, não sobre defeito.
        """
        token = self._token()
        sessao = self.env["gz.clinica.paciente.sessao"].sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        sessao.validade = fields.Datetime.subtract(
            fields.Datetime.now(), days=1)
        self.assertIsNone(self.Acesso.gz_paciente_do_token(token))

    def test_revogar_invalida(self):
        """Paciente trocou de celular, perdeu o aparelho, encerrou
        cadastro."""
        token = self._token()
        acesso = self.Acesso.sudo().search(
            [("paciente_id", "=", self.paciente.id)])
        acesso.action_gz_revogar()
        self.assertIsNone(self.Acesso.gz_paciente_do_token(token))

    def test_registra_ultimo_acesso(self):
        token = self._token()
        self.Acesso.gz_paciente_do_token(token)
        acesso = self.Acesso.sudo().search(
            [("paciente_id", "=", self.paciente.id)])
        self.assertTrue(acesso.ultimo_acesso)

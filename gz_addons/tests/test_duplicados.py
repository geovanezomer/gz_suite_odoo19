# -*- coding: utf-8 -*-
"""Detecção de contatos duplicados, agora ativada.

O motor tinha 351 linhas e estava completo; o que faltava eram os oito
campos de res.config.settings que a tela referencia. Sem eles, nada era
declarado no manifest e a funcionalidade ficava inerte — invisível,
porque código não declarado não gera erro.

Estes testes existem tanto para verificar o comportamento quanto para
travar a ativação: se alguém remover a declaração do model ou das views,
eles quebram.
"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_duplicados")
class TestDuplicados(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Partner = cls.env["res.partner"]
        cls.param = cls.env["ir.config_parameter"].sudo()

    def _config(self, ativo=True, modo="bloquear"):
        self.param.set_param("gz_addons.dup_ativo", "True" if ativo else "False")
        self.param.set_param("gz_addons.dup_modo", modo)
        self.param.set_param("gz_addons.dup_chaves",
                             "gz_doc_norm,gz_email_norm,gz_fone_norm")

    # ── A funcionalidade está ligada ──────────────────────────────────

    def test_campos_normalizados_existem(self):
        """Se o model deixar de ser declarado, some tudo em silêncio."""
        for campo in ("gz_doc_norm", "gz_email_norm", "gz_fone_norm",
                      "gz_nome_norm"):
            self.assertIn(campo, self.Partner._fields,
                          "o motor de duplicados não está carregando")

    def test_ponte_de_configuracao_existe(self):
        """Os oito campos que a view espera. Sem eles a tela de
        Configurações quebra ao abrir — foi o motivo de a funcionalidade
        nunca ter sido ligada."""
        campos = self.env["res.config.settings"]._fields
        for campo in ("gz_dup_ativo", "gz_dup_modo", "gz_dup_por_doc",
                      "gz_dup_por_email", "gz_dup_por_fone", "gz_dup_chaves",
                      "gz_dup_incluir_arquivados", "gz_dup_ignorar_filhos",
                      "gz_dup_por_empresa"):
            self.assertIn(campo, campos, "campo %s ausente" % campo)

    def test_acao_de_auditoria_registrada(self):
        acao = self.env.ref("gz_addons.action_gz_contatos_duplicados",
                            raise_if_not_found=False)
        self.assertTrue(acao, "a ação de auditoria não foi declarada")

    # ── Normalização ──────────────────────────────────────────────────

    def test_telefone_normaliza_formatos_diferentes(self):
        """'(48) 3433-4433' e '+55 48 3433 4433' são o mesmo número."""
        a = self.Partner.create({"name": "A", "phone": "(48) 3433-4433"})
        b = self.Partner.new({"name": "B", "phone": "+55 48 3433 4433"})
        b._compute_gz_chaves()
        self.assertTrue(a.gz_fone_norm)
        self.assertEqual(a.gz_fone_norm, b.gz_fone_norm)

    def test_documento_ignora_pontuacao(self):
        a = self.Partner.create({"name": "C", "vat": "529.982.247-25"})
        b = self.Partner.new({"name": "D", "vat": "52998224725"})
        b._compute_gz_chaves()
        self.assertEqual(a.gz_doc_norm, b.gz_doc_norm)

    # ── Comportamento ─────────────────────────────────────────────────

    def test_bloqueio_impede_documento_repetido(self):
        self._config(modo="bloquear")
        self.Partner.create({"name": "Original", "vat": "11444777000161"})
        with self.assertRaises(ValidationError):
            self.Partner.create({"name": "Cópia", "vat": "11.444.777/0001-61"})

    def test_aviso_nao_impede_salvar(self):
        """Modo padrão. Bloqueio numa base com duplicidades antigas
        travaria o operador em cadastros legítimos."""
        self._config(modo="aviso")
        self.Partner.create({"name": "Um", "email": "teste@convsul.com.br"})
        segundo = self.Partner.create(
            {"name": "Dois", "email": "TESTE@convsul.com.br"})
        self.assertTrue(segundo.id, "o modo aviso não pode bloquear")

    def test_desligado_nao_verifica(self):
        self._config(ativo=False)
        self.Partner.create({"name": "X", "vat": "22222222000191"})
        self.Partner.create({"name": "Y", "vat": "22222222000191"})

    def test_duplicidade_dentro_do_mesmo_lote(self):
        """Importação de planilha é onde duplicata entra em massa — e o
        create em lote não veria a colisão consultando só o banco."""
        self._config(modo="bloquear")
        with self.assertRaises(ValidationError):
            self.Partner.create([
                {"name": "Linha 1", "vat": "33333333000181"},
                {"name": "Linha 2", "vat": "333.333.33/0001-81"},
            ])

    # ── A ponte booleanos ↔ lista ─────────────────────────────────────

    def test_config_traduz_booleanos_para_chaves(self):
        cfg = self.env["res.config.settings"].create({})
        cfg.gz_dup_por_doc = True
        cfg.gz_dup_por_email = False
        cfg.gz_dup_por_fone = True
        cfg._inverse_gz_dup_chaves()
        self.assertIn("gz_doc_norm", cfg.gz_dup_chaves)
        self.assertNotIn("gz_email_norm", cfg.gz_dup_chaves)
        self.assertIn("gz_fone_norm", cfg.gz_dup_chaves)

    def test_auditoria_encontra_a_base_ja_suja(self):
        """O bloqueio impede duplicidades NOVAS; a auditoria é o que
        acha as que já estavam lá."""
        self._config(ativo=False)
        self.Partner.create({"name": "Velho 1", "vat": "44444444000172"})
        self.Partner.create({"name": "Velho 2", "vat": "44444444000172"})
        acao = self.Partner.action_gz_listar_duplicados()
        self.assertEqual(acao["res_model"], "res.partner")
        ids = acao["domain"][0][2]
        self.assertGreaterEqual(len(ids), 2)

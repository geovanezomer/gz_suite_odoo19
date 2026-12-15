# -*- coding: utf-8 -*-
"""ARQ-1/2/3 (pacote B, 12/11/2026): os verificadores estáticos do `gz_base/lint.py`.

Cada detector tem aqui o seu "morde": um arquivo plantado numa pasta temporária, com o certo e o
errado lado a lado. A varredura da suíte e as catracas ficam em `test_b3_catracas.py`.

Falha na 19.0.2.5.0: `odoo.addons.gz_base.lint` não existia.
"""
import os
import tempfile

from odoo.tests import TransactionCase, tagged


def _plantar(pasta, arquivos):
    for relativo, texto in arquivos.items():
        caminho = os.path.join(pasta, relativo)
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, "w", encoding="utf-8") as arquivo:
            arquivo.write(texto)


@tagged("post_install", "-at_install", "gz_base", "gz_b3")
class TestDetectores(TransactionCase):

    def test_datas_utc(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as pasta:
            _plantar(pasta, {
                "tests/t.py": "x = date.today()\n",            # teste fica fora
                "migrations/1/post.py": "x = date.today()\n",  # migração também
                "m.py": (
                    "class M:\n"
                    "    d = fields.Date(default=fields.Date.context_today)\n"      # 2
                    "    e = fields.Date(default=fields.Date.today)\n"              # 3
                    "    def a(self):\n"
                    "        return fields.Date.context_today(self)\n"             # 5
                    "    def b(self):\n"
                    "        return date.today(), datetime.today()\n"               # 7 (2)
                    "    def c(self):\n"
                    "        return fields.Datetime.now().date()\n"                # 9
                    "    def d(self):\n"
                    "        return datetime.now().date()  # data-utc: carimbo do provedor\n"
                    "    def e(self):\n"
                    "        return hoje(self.env, self.company_id)\n"              # certo
                    "    def f(self):\n"
                    "        return datetime.now(fuso).date(), fields.Datetime.now()\n"),  # certo
            })
            self.assertEqual(lint.datas_utc(pasta), [
                "m.py:2 M context_today", "m.py:3 M Date.today", "m.py:5 a context_today",
                "m.py:7 b date.today", "m.py:7 b datetime.today", "m.py:9 c Datetime.now().date"])

    def test_excepts_sem_savepoint(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as pasta:
            _plantar(pasta, {"m.py": (
                "def grava_e_engole(rec):\n"
                "    try:\n"
                "        rec.write({'a': 1})\n"
                "    except Exception:\n"                     # 4: acusa
                "        pass\n"
                "def com_savepoint(rec):\n"
                "    try:\n"
                "        with rec.env.cr.savepoint():\n"
                "            rec.write({'a': 1})\n"
                "    except Exception:\n"
                "        pass\n"
                "def relanca(rec):\n"
                "    try:\n"
                "        rec.create({})\n"
                "    except Exception:\n"
                "        raise\n"
                "def so_le(rec):\n"
                "    try:\n"
                "        int(rec.name)\n"
                "    except Exception:\n"
                "        pass\n"
                "def nu(rec):\n"
                "    try:\n"
                "        rec.message_post(body='x')\n"
                "    except:\n"                              # 25: acusa (except nu)
                "        pass\n"
                "def revisto(rec):\n"
                "    try:\n"
                "        rec.unlink()\n"
                "    except Exception:  # sem-savepoint: outro cursor\n"
                "        pass\n"
                "def estreito(rec):\n"
                "    try:\n"
                "        rec.unlink()\n"
                "    except ValueError:\n"
                "        pass\n")})
            self.assertEqual(lint.excepts_sem_savepoint(pasta),
                             ["m.py:25 nu", "m.py:4 grava_e_engole"])

    def test_acoplamentos_escondidos(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as pasta:
            _plantar(pasta, {
                "tests/t.py": "ok = 'x.y' in self.env\n",
                "m.py": (
                    "def a(self):\n"
                    "    if 'gz.clinica.paciente' in self.env:\n"          # 2
                    "        pass\n"
                    "    if \"sale.order\" not in request.env:\n"          # 4
                    "        pass\n"
                    "    if 'chave' in self.env.context:\n"                # contexto: não
                    "        pass\n"
                    "    return 'a.b' in env and 'semponto' in self.env\n"),  # 8 (só o com ponto)
            })
            self.assertEqual(lint.acoplamentos_escondidos(pasta), [
                "m.py:2 a gz.clinica.paciente", "m.py:4 a sale.order", "m.py:8 a a.b"])

    def test_versao_x_changelog(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as raiz:
            _plantar(raiz, {
                "ok/__manifest__.py": "{'name': 'ok', 'version': '19.0.1.2.0'}",
                "ok/CHANGELOG.md": "# Changelog\n\nTexto.\n\n## 19.0.1.2.0 — 12/11\n\n## 19.0.1.1.0\n",
                "ok/README.md": "# ok\n\nVersão 19.0.1.2.0.\n",
                "atras/__manifest__.py": "{'name': 'a', 'version': '19.0.1.3.0'}",
                "atras/CHANGELOG.md": "# Changelog\n\n## LEGADO\n\n## 19.0.1.2.0 — 01/11\n",
                "sem/__manifest__.py": "{'name': 's', 'version': '19.0.1.0.0'}",
                "readme/__manifest__.py": "{'name': 'r', 'version': '19.0.1.1.0'}",
                "readme/CHANGELOG.md": "## [19.0.1.1.0] - 2026-11-12\n",
                # a abertura cita outra versão da série: o README mente
                "readme/README.md": "# r\n\nVersão 19.0.1.0.0 (escrito em 10/2026).\n",
                # README sem versão na abertura é aceito (no 19 o README é opcional)
                "semversao/__manifest__.py": "{'name': 'v', 'version': '19.0.2.0.0'}",
                "semversao/CHANGELOG.md": "## 19.0.2.0.0\n",
                "semversao/README.md": "# v\n\nPorte do 18.0.1.0.0.\n",
            })
            self.assertEqual(lint.versao_x_changelog(os.path.join(raiz, "ok")), [])
            self.assertEqual(lint.versao_x_changelog(os.path.join(raiz, "atras")),
                             ["atras: manifesto em 19.0.1.3.0, CHANGELOG começa em 19.0.1.2.0"])
            self.assertEqual(lint.versao_x_changelog(os.path.join(raiz, "sem")), ["sem: sem CHANGELOG.md"])
            self.assertEqual(lint.versao_x_changelog(os.path.join(raiz, "readme")),
                             ["readme: README abre com 19.0.1.0.0, manifesto em 19.0.1.1.0"])
            self.assertEqual(lint.versao_x_changelog(os.path.join(raiz, "semversao")), [])

    def test_modulos_da_suite(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as raiz:
            _plantar(raiz, {
                "gz_a/__manifest__.py": "{'name': 'a', 'version': '19.0.1.0.0'}",
                "gz_ponte/__manifest__.py": "{'name': 'p', 'version': '19.0.1.0.0', 'auto_install': True}",
                "whatsapp_mkt/__manifest__.py": "{'name': 'w'}",
                "payment_asaas_novo/__manifest__.py": "{'name': 'p'}",
                "base_accounting_kit/__manifest__.py": "{'name': 'terceiro'}",
                "gz_sem_manifesto/x.py": "",
            })
            self.assertEqual([nome for nome, _caminho in lint.modulos_da_suite(raiz)],
                             ["gz_a", "gz_ponte", "payment_asaas_novo", "whatsapp_mkt"])
            self.assertEqual([nome for nome, _caminho in lint.modulos_da_suite(raiz, pontes=False)],
                             ["gz_a", "payment_asaas_novo", "whatsapp_mkt"])

# -*- coding: utf-8 -*-
"""ARQ-1/2/3 (pacote B, 12/11/2026): catracas que só descem, e versão × CHANGELOG.

Catraca = a contagem de HOJE congelada por módulo (`catraca_b3.py`). O teste reprova só quando
um módulo SOBE acima do teto ou quando um módulo sem teto aparece com achado (módulo novo nasce em
zero). Quando a contagem cai, não reprova: registra no log, e quem integra baixa o teto.

Não abre rodada de limpeza — impede a dívida de crescer. Cada obra que tocar um arquivo pode
baixar o número, trocando:

* data UTC/do usuário → ``odoo.addons.gz_base.hoje.hoje(env, empresa)`` (ou ``# data-utc: motivo``);
* ``except Exception`` que engole erro de banco → ``with self.env.cr.savepoint():`` em volta do que
  grava (ou ``# sem-savepoint: motivo`` na linha do ``except``, depois de revisto);
* ``"modelo" in self.env`` num módulo principal → ponte ``auto_install`` (`_deploy/REGRA_PONTES.md`).

Versão × CHANGELOG não é catraca: está zerada (pacote B3) e fica zerada.
"""
import logging
import pathlib

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

from . import catraca_b3

_logger = logging.getLogger(__name__)


def _raiz():
    return str(pathlib.Path(get_module_path("gz_base")).parent)


@tagged("post_install", "-at_install", "gz_base", "gz_b3", "gz_padroes")
class TestCatracas(TransactionCase):

    def _conferir(self, nome, detector, tetos, pontes=True):
        from odoo.addons.gz_base import lint
        acima, sem_teto, caiu = {}, {}, {}
        for modulo, caminho in lint.modulos_da_suite(_raiz(), pontes=pontes):
            achados = detector(caminho)
            teto = tetos.get(modulo, 0)
            if len(achados) > teto:
                (acima if modulo in tetos else sem_teto)[modulo] = (teto, len(achados), achados)
            elif len(achados) < teto:
                caiu[modulo] = (teto, len(achados))
        if caiu:
            _logger.info("GZ CATRACA %s caiu (teto → medido; baixe o teto em catraca_b3.py): %s",
                         nome, caiu)
        mensagem = "\n".join(
            "  %s: teto %s, medido %s\n      %s" % (m, t, n, "\n      ".join(a))
            for m, (t, n, a) in sorted({**acima, **sem_teto}.items()))
        self.assertFalse(acima or sem_teto,
                         "a catraca %s só desce (módulo novo nasce em zero):\n%s" % (nome, mensagem))

    def test_datas_utc(self):
        from odoo.addons.gz_base import lint
        self._conferir("DATA UTC (use gz_base.hoje)", lint.datas_utc,
                       catraca_b3.PENDENTES_DATA_UTC)

    def test_excepts_sem_savepoint(self):
        from odoo.addons.gz_base import lint
        self._conferir("EXCEPT SEM SAVEPOINT", lint.excepts_sem_savepoint,
                       catraca_b3.PENDENTES_EXCEPT_SEM_SAVEPOINT)

    def test_acoplamentos_escondidos(self):
        from odoo.addons.gz_base import lint
        self._conferir("ACOPLAMENTO ESCONDIDO (\"modelo\" in env num principal)",
                       lint.acoplamentos_escondidos, catraca_b3.PENDENTES_ACOPLAMENTO,
                       pontes=False)

    def test_versao_do_manifesto_igual_ao_changelog(self):
        """ARQ-2/ENG-11: o topo do CHANGELOG é a versão do manifesto, em todo módulo da suíte."""
        from odoo.addons.gz_base import lint
        problemas = []
        for _modulo, caminho in lint.modulos_da_suite(_raiz()):
            problemas += lint.versao_x_changelog(caminho)
        self.assertEqual(problemas, [], "versão do manifesto × CHANGELOG (régua em "
                                        "_deploy/VERSIONAMENTO.md)")

    def test_catraca_morde(self):
        """O mesmo `_conferir` reprova o módulo que subiu e o módulo novo com achado."""
        with self.assertRaises(AssertionError):
            self._conferir("teste", lambda caminho: ["x"], {})
        with self.assertRaises(AssertionError):
            self._conferir("teste", lambda caminho: ["x", "y"], {"gz_base": 1})

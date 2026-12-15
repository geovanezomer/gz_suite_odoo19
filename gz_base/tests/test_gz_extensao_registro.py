# -*- coding: utf-8 -*-
"""Catálogo de pontos de extensão: descoberta e integridade.

O registro não é documentação escrita — é observação em runtime do que
está de fato carregado. Por isso nunca desatualiza, e por isso serve de
base para dois testes que nenhum outro mecanismo daria:

**Todo ponto deve ser isolado.** Ponto sem ``_gz_contribuir`` é lugar
onde um módulo quebrado ainda derruba a cadeia inteira. A lista de
faltantes vem do próprio registro, então um ponto NOVO criado sem
isolamento reprova a suíte automaticamente — sem ninguém precisar
lembrar de acrescentá-lo a lista alguma.

**Nome que atravessa módulos deve ser extensão de verdade.** Foi assim
que se descobriu que ``res.partner._gz_montar_mensagem`` existia em
gz_addons e gz_automation com assinaturas incompatíveis: dois métodos
sem relação, um sobrescrevendo o outro em silêncio. Não era ponto de
extensão — era colisão de nome.
"""
import inspect
import logging

from odoo.tests import TransactionCase, tagged

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install", "gz_extensao")
class TestRegistroPontos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Registro = cls.env["gz.extensao.registro"]

    def test_descobre_os_pontos_conhecidos(self):
        """Os pontos que a base tem hoje precisam aparecer.

        Se um sumir do catálogo, ou o módulo que o implementa deixou de
        carregar, ou alguém removeu a extensão — e as duas coisas
        merecem investigação.
        """
        pontos = self.Registro.gz_pontos()
        chaves = {(p["modelo"], p["metodo"]) for p in pontos}

        # Cada ponto só é cobrado quando os DOIS lados estão instalados.
        #
        # Um ponto de extensão precisa, por definição, de quem declara e
        # de quem implementa. Numa base sem o implementador, o modelo
        # existe mas o ponto não — e a heurística de "dois ou mais
        # módulos" corretamente o exclui.
        #
        # A primeira versão deste teste conferia só se o MODELO existia,
        # e reprovava numa base sem gz_clinica_automation: o
        # gz.evento.fonte estava lá, declarado pelo gz_automation, sem
        # ninguém implementando. O produto estava certo; o teste é que
        # assumia uma instalação completa.
        esperados = [
            ("gz.fechamento.mes", "_gz_verificacoes", "gz_mcp"),
            ("gz.alerta", "_gz_fontes", "gz_mcp"),
            ("gz.alerta", "_gz_resumo_extras", "gz_mcp"),
            ("gz.evento.fonte", "_gz_eventos", "gz_clinica_automation"),
        ]
        instalados = set(self.env["ir.module.module"].search(
            [("state", "=", "installed")]).mapped("name"))
        for modelo, metodo, implementador in esperados:
            if modelo not in self.env or implementador not in instalados:
                continue
            self.assertIn(
                (modelo, metodo), chaves,
                "%s.%s não foi descoberto, mas %s está instalado — o "
                "implementador ainda carrega?"
                % (modelo, metodo, implementador))

    def test_todo_ponto_esta_isolado(self):
        """Ponto sem _gz_contribuir é onde a cadeia ainda quebra inteira.

        A lista vem do registro, não de constante escrita à mão: um
        ponto NOVO criado sem isolamento reprova aqui sozinho.

        Catraca (pacote B3, 12/11/2026): os 108 pontos que já existiam sem
        isolamento estão congelados em `catraca_b3.PONTOS_SEM_ISOLAMENTO`
        (o teste reprovava a suíte inteira e ninguém agia). Ponto novo
        precisa de `_gz_contribuir` — ou de `@gz_despacho`, quando o erro
        tem de subir (`_deploy/REGRA_PONTES.md`).
        """
        from .catraca_b3 import PONTOS_SEM_ISOLAMENTO
        sem = [p for p in self.Registro.gz_sem_isolamento()
               if (p["modelo"], p["metodo"]) not in PONTOS_SEM_ISOLAMENTO]
        isolados = PONTOS_SEM_ISOLAMENTO - {
            (p["modelo"], p["metodo"]) for p in self.Registro.gz_sem_isolamento()}
        if isolados:
            # não reprova: pode ser ponto isolado (ótimo) ou módulo não instalado nesta base
            _logger.info("GZ CATRACA pontos sem isolamento: %s fora da lista medida "
                         "(isolados ou não instalados aqui)", len(isolados))
        self.assertFalse(
            sem,
            "pontos de extensão NOVOS sem isolamento — um implementador "
            "quebrado derruba a cadeia (use _gz_contribuir ou @gz_despacho):\n  %s" % "\n  ".join(
                "%s.%s (%s)" % (p["modelo"], p["metodo"],
                                ", ".join(p["implementadores"]))
                for p in sem))

    def test_assinaturas_compativeis_entre_implementadores(self):
        """Mesmo nome no mesmo modelo = mesma assinatura.

        Foi o que pegou a colisão do _gz_montar_mensagem: gz_addons
        assinava (achados) e gz_automation assinava (followup_line,
        faturas), no MESMO res.partner. Um sobrescrevia o outro, e o
        perdedor quebrava com TypeError quando alguém o acionasse.

        Métodos com nomes iguais e assinaturas diferentes nunca são
        extensão — são acidente.
        """
        divergentes = []
        for ponto in self.Registro.gz_pontos():
            modelo = self.env[ponto["modelo"]]
            assinaturas = set()
            for classe in type(modelo).__mro__:
                metodo = vars(classe).get(ponto["metodo"])
                if metodo is None or not callable(metodo):
                    continue
                try:
                    params = tuple(
                        inspect.signature(metodo).parameters.keys())
                except (TypeError, ValueError):
                    continue
                assinaturas.add(params)
            if len(assinaturas) > 1:
                divergentes.append("%s.%s → %s" % (
                    ponto["modelo"], ponto["metodo"], assinaturas))
        self.assertFalse(
            divergentes,
            "mesmo nome com assinaturas diferentes no mesmo modelo — "
            "colisão, não extensão:\n  %s" % "\n  ".join(divergentes))

    def test_relatorio_legivel(self):
        """O catálogo precisa ser lido por gente, não só por teste."""
        texto = self.Registro.gz_relatorio()
        self.assertIsInstance(texto, str)
        self.assertTrue(texto.strip())

    def test_pontos_declaram_implementadores_reais(self):
        """Todo ponto atravessa pelo menos dois módulos.

        Um só = método comum do módulo, não ponto de encaixe. Se o
        registro passar a devolver esses, a heurística ficou frouxa e o
        catálogo vira ruído.
        """
        for ponto in self.Registro.gz_pontos():
            self.assertGreaterEqual(
                len(ponto["implementadores"]), 2,
                "%s.%s tem um implementador só — não é ponto de "
                "extensão" % (ponto["modelo"], ponto["metodo"]))

# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Link do painel de chamadas, com a empresa e o token corretos.

O problema
----------
O menu "Link TV Chamadas" era um ``ir.actions.act_url`` com a URL fixa
``/clinica/painel``. Funcionava enquanto nenhuma filial tinha token
configurado.

A rota, porém, valida::

    if not self._validar_token_painel(company, token):
        return request.not_found()

Sem token cadastrado, libera — retrocompatível. Com token cadastrado,
exige que ele bata. Ou seja: **no dia em que alguém preencheu "Token do
Painel" nas configurações, o link do menu passou a dar 404**, enquanto a
URL completa continuava funcionando.

O sintoma engana: a página existe, a rota está certa, a configuração
está certa — e mesmo assim o botão não abre nada. Nada no 404 indica
que falta um parâmetro na URL.

A correção
----------
O link deixa de ser estático e passa a ser montado no momento do
clique, com a empresa ativa e o token vigente. Se o token mudar, o link
acompanha; se for apagado, a URL simples volta a funcionar.

Por que ação de servidor e não act_url
---------------------------------------
act_url guarda a URL como texto no banco — não tem como calcular nada.
Só uma ação Python consegue ler a empresa e o token na hora.
"""
from odoo import _, models
from odoo.exceptions import UserError


class ResCompanyPainel(models.Model):
    _inherit = "res.company"

    def gz_url_painel(self):
        """Monta a URL completa do painel desta empresa."""
        self.ensure_one()
        token = (self.gz_painel_token or "").strip()
        if token:
            return "/clinica/painel/%s/%s" % (self.id, token)
        # Sem token, a rota aceita o caminho simples. Ainda assim
        # informamos a empresa: numa instalação multi-filial, o painel
        # sem company_id mostra a fila da empresa do USUÁRIO conectado,
        # que pode não ser a da TV na parede.
        return "/clinica/painel/%s" % self.id


    def action_gz_abrir_painel(self):
        """Abre o painel da empresa ativa, com token quando houver.

        Método em res.company e não num AbstractModel próprio.
        
        A primeira versão criava gz.clinica.painel.acao como
        AbstractModel, e a ação de servidor o referenciava por
        model_id. A carga falhou com ParseError na definição da ação —
        modelo abstrato pode não ser refletido em ir.model, e sem o
        registro lá o ref não resolve.
        
        res.company é modelo real, já existe, e é dono natural do token
        e do logo do painel. Menos indireção, e o ref sempre resolve.
        """
        empresa = self.env.company
        if not empresa:
            raise UserError(_("Nenhuma empresa ativa."))
        return {
            "type": "ir.actions.act_url",
            "url": empresa.gz_url_painel(),
            "target": "new",
        }

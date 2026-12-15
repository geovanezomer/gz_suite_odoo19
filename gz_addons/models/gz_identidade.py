# -*- coding: utf-8 -*-
"""Identidade do sistema: nome, menus de terceiros, debug e seguidores.

ESTUDO DE REFERÊNCIA (07/09/2026)
=================================
O `app_odoo_customize` (odooai.cn, LGPL-3) resolve as mesmas quatro
coisas. Não copiamos o código — estudamos o comportamento, achamos
quatro defeitos e escrevemos a nossa versão sem eles. O que segue
documenta cada um, porque o motivo de fazer diferente é a parte que
não se enxerga lendo o resultado.

**Defeito 1 — marreta no `_render_template`.** Eles sobrescrevem o
render de QWeb e forçam `values["title"]` em TODO template, sem
guarda. Isso atropela qualquer template que defina o próprio título e
custa uma leitura de parâmetro por render. Aqui o nome entra só no
`session_info`, que é onde o cliente web o lê.

**Defeito 2 — treze leituras por carregamento de página.** O
`session_info` deles chama `get_param` treze vezes; cada chamada é uma
busca em `ir_config_parameter`, e `session_info` roda a cada abertura.
Aqui é UMA leitura em lote, com cache invalidado na escrita.

**Defeito 3 — nome global.** Um único nome para a base inteira. A
Convsul tem cinco empresas; o nome cai para o da empresa ativa quando
não configurado, em vez de para a marca de um fornecedor.

**Defeito 4 — o seguidor: eles quebram o "Seguir".** O
`message_subscribe` deles retorna `True` sem fazer nada quando a
opção está ligada. Ou seja: o usuário clica em Seguir e **não
segue** — sem erro, sem aviso. Isso não é "parar o seguidor
automático", é desligar a inscrição inteira, inclusive o ato
deliberado de alguém que quer acompanhar o registro.

E há um defeito de versão junto: a assinatura deles é
`message_subscribe(partner_ids, channel_ids, subtype_ids)`, mas o
Odoo 19 é `message_subscribe(partner_ids, subtype_ids)` — verificado
no fonte. `channel_ids` não existe mais. Uma chamada posicional joga
os subtypes no parâmetro errado e eles somem em silêncio.

Aqui só o AUTOMÁTICO é suprimido (`_message_auto_subscribe_*`).
Seguir a mão continua funcionando, que é o comportamento correto.
"""
import logging

from odoo import api, fields, models, tools

_logger = logging.getLogger(__name__)

#: Parâmetros lidos em lote. Uma busca só, em vez de uma por chave.
_CHAVES_IDENTIDADE = (
    "gz_addons.system_name",
    "gz_addons.ocultar_documentacao",
    "gz_addons.ocultar_minha_conta",
    "gz_addons.debug_restrito",
    "gz_addons.sem_seguidor_automatico",
    "gz_addons.modelos_sem_seguidor",
    "gz_addons.form_ux",
)


class IrConfigParameterGz(models.Model):
    _inherit = "ir.config_parameter"

    @api.model
    @tools.ormcache()
    def _gz_identidade(self):
        """Todos os parâmetros de identidade numa busca só.

        `ormcache` sem argumentos: o resultado é o mesmo para toda a
        base e muda raramente. A invalidação vem do write/create/unlink
        abaixo — sem ela o cache seguraria valor velho até o próximo
        restart, e o operador salvaria a configuração sem ver efeito.
        É o mesmo defeito que a auditoria de hoje achou três vezes:
        número guardado sem quem o atualize.
        """
        registros = self.sudo().search_read(
            [("key", "in", list(_CHAVES_IDENTIDADE))], ["key", "value"])
        return {r["key"]: r["value"] for r in registros}

    def _gz_limpar_cache_identidade(self):
        self.env.registry.clear_cache()

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        if any(v.get("key") in _CHAVES_IDENTIDADE for v in vals_list):
            self._gz_limpar_cache_identidade()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if any(r.key in _CHAVES_IDENTIDADE for r in self):
            self._gz_limpar_cache_identidade()
        return res

    def unlink(self):
        atinge = any(r.key in _CHAVES_IDENTIDADE for r in self)
        res = super().unlink()
        if atinge:
            self._gz_limpar_cache_identidade()
        return res


class IrHttpGz(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        """Leva a identidade ao cliente web — em UMA leitura.

        O cliente usa `gz_system_name` no título da aba e os três
        `gz_ocultar_*` para esconder os itens do menu do usuário que
        levam para fora (documentação, suporte, minha conta).
        """
        info = super().session_info()
        info.update(self._gz_info_identidade())
        return info

    def _gz_info_identidade(self):
        """As chaves da identidade, sem depender da sessão web.

        Separado do `session_info` (26/09/2026): o `session_info` do core
        exige requisição ativa, e testar a identidade por ele falhava em
        base com módulos que leem o `request` ali ("object is not bound").
        """
        info = {}
        try:
            param = self.env["ir.config_parameter"]._gz_identidade()
        except Exception:  # noqa: BLE001
            # Identidade é cosmético: falhar aqui derrubaria o login.
            _logger.warning("GZ: identidade indisponível na sessão.",
                            exc_info=True)
            return info

        # Sem nome configurado, cai para a EMPRESA — nunca para a
        # marca de um fornecedor, que é o que o módulo estudado faz.
        nome = (param.get("gz_addons.system_name") or "").strip()
        if not nome:
            empresa = self.env.company
            nome = empresa.name or ""
        info["gz_system_name"] = nome

        def ligado(chave):
            return str(param.get(chave, "")).lower() in ("true", "1")

        info["gz_ocultar_documentacao"] = ligado(
            "gz_addons.ocultar_documentacao")
        # "Minha conta" fica OPCIONAL e desligado por padrão: é o item
        # onde o usuário troca a própria senha e a preferência de
        # idioma. Escondê-lo sem querer transforma "quero mudar minha
        # senha" em chamado para o suporte.
        info["gz_ocultar_minha_conta"] = ligado(
            "gz_addons.ocultar_minha_conta")
        # Campos de formulário com contorno visível. Desligado por
        # padrão: mudar a aparência de TODOS os formulários é decisão
        # que se toma testando, não que se herda de um upgrade.
        info["gz_form_ux"] = ligado("gz_addons.form_ux")
        return info


class MailThreadGz(models.AbstractModel):
    _inherit = "mail.thread"

    def _gz_sem_seguidor_auto(self):
        """A supressão vale para este modelo?

        Duas camadas, e a segunda é a que o módulo estudado não tem:

        1. chave geral `sem_seguidor_automatico`;
        2. lista `modelos_sem_seguidor` — quando preenchida, SÓ os
           modelos listados são afetados.

        A granularidade importa numa clínica: não faz sentido que o
        responsável comercial vire seguidor do prontuário de um
        paciente por ter mexido no cadastro dele, mas continua fazendo
        todo sentido que o time siga a fatura e a tarefa. Tudo-ou-nada
        obriga a escolher entre privacidade e rastreabilidade, e as
        duas são necessárias.
        """
        try:
            param = self.env["ir.config_parameter"]._gz_identidade()
        except Exception:  # noqa: BLE001
            return False
        if str(param.get("gz_addons.sem_seguidor_automatico", "")
               ).lower() not in ("true", "1"):
            return False
        lista = (param.get("gz_addons.modelos_sem_seguidor") or "").strip()
        if not lista:
            return True
        modelos = {m.strip() for m in lista.replace(",", " ").split()}
        return self._name in modelos

    def _message_auto_subscribe_followers(self, updated_values,
                                          default_subtype_ids):
        """Só o AUTOMÁTICO é suprimido.

        `message_subscribe` NÃO é tocado de propósito — quem clica em
        Seguir está tomando uma decisão, e o sistema que ignora a
        decisão em silêncio é pior que o que não a oferece.
        """
        if self._gz_sem_seguidor_auto():
            return []
        return super()._message_auto_subscribe_followers(
            updated_values, default_subtype_ids)

    def _message_auto_subscribe_notify(self, partner_ids, template):
        if self._gz_sem_seguidor_auto():
            return True
        return super()._message_auto_subscribe_notify(
            partner_ids, template)


class ResUsersGz(models.Model):
    _inherit = "res.users"

    def _is_internal(self):
        return super()._is_internal()

    @api.model
    def gz_pode_debug(self):
        """Quem pode ligar o modo debug.

        MELHORIA SOBRE O ESTUDADO: eles restringem ao ADMIN. Isso
        resolve o problema (usuário comum vendo a estrutura de modelos
        numa base com dado de saúde) criando outro: para dar debug a
        um desenvolvedor você teria de torná-lo administrador do
        sistema — muito mais poder do que a necessidade pedia.

        Aqui é um GRUPO próprio. Quem está nele liga o debug e nada
        mais; quem não está, não liga. Administrador continua podendo,
        porque o grupo é implicado por `base.group_system`.
        """
        self.ensure_one()
        param = self.env["ir.config_parameter"]._gz_identidade()
        if str(param.get("gz_addons.debug_restrito", "")).lower() \
                not in ("true", "1"):
            return True
        return self.has_group("gz_addons.group_gz_debug")


class ResConfigSettingsIdentidade(models.TransientModel):
    _inherit = "res.config.settings"

    gz_system_name = fields.Char(
        string="Nome do sistema",
        config_parameter="gz_addons.system_name",
        help="Aparece no título da aba do navegador e nas telas que "
             "citam o produto. Em branco, usa o nome da empresa "
             "ativa — nunca o nome de um fornecedor.")
    gz_ocultar_documentacao = fields.Boolean(
        string="Ocultar 'Ajuda'",
        config_parameter="gz_addons.ocultar_documentacao",
        help="Tira do menu do usuário o item 'Ajuda', que leva à "
             "documentação do Odoo. No Odoo 19 documentação e "
             "suporte são o MESMO item (id `support`) — por isso uma "
             "opção só, e não duas como parecia à primeira vista.")
    gz_ocultar_minha_conta = fields.Boolean(
        string="Ocultar 'Minha conta'",
        config_parameter="gz_addons.ocultar_minha_conta",
        help="OPCIONAL e desligado por padrão: é onde o usuário troca "
             "a própria senha e o idioma. Escondendo, cada troca de "
             "senha vira chamado para você.")
    gz_debug_restrito = fields.Boolean(
        string="Restringir modo debug",
        config_parameter="gz_addons.debug_restrito",
        help="Ligado, só quem está no grupo 'Modo debug' consegue "
             "ativá-lo. Numa base com dado de saúde, o debug expõe "
             "estrutura de modelos e campos a quem não precisa.")
    gz_form_ux = fields.Boolean(
        string="Campos de formulário com contorno visível",
        config_parameter="gz_addons.form_ux",
        help="O Odoo esconde a borda dos campos até o mouse passar "
             "por cima, então o formulário se lê como uma página de "
             "texto: não dá para distinguir campo editável de rótulo, "
             "nem obrigatório vazio de preenchido. Ligado, cada campo "
             "editável ganha uma caixa com a marca do tipo dele — "
             "seta no seletor, calendário na data, moeda no monetário. "
             "Valor somente-leitura continua sem caixa: caixa em algo "
             "que não se edita é mentira visual.")
    gz_sem_seguidor_automatico = fields.Boolean(
        string="Não adicionar seguidor automaticamente",
        config_parameter="gz_addons.sem_seguidor_automatico",
        help="Impede que o Odoo inscreva pessoas no chatter por causa "
             "de um campo de responsável. Seguir manualmente continua "
             "funcionando — é decisão de quem clica.")
    gz_modelos_sem_seguidor = fields.Char(
        string="Somente nestes modelos",
        config_parameter="gz_addons.modelos_sem_seguidor",
        help="Nomes técnicos separados por vírgula (ex.: "
             "gz.clinica.consulta, gz.clinica.prontuario). Em branco, "
             "a supressão vale para todos. Preenchido, protege o "
             "prontuário sem tirar a rastreabilidade da fatura.")

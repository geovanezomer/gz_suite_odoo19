# -*- coding: utf-8 -*-
import secrets
import unicodedata

from odoo import fields, models

from odoo.addons.gz_base.hoje import FUSO_PADRAO  # noqa: F401 — importado daqui pelos relatórios
from odoo.addons.gz_base.hoje import fuso as fuso_da_unidade
from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade


def _gerar_token_painel():
    return secrets.token_urlsafe(16)


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_checkin_token = fields.Char(
        "Token do totem", copy=False,
        help="Token PRÓPRIO do totem de auto check-in (auditoria de 28/09/2026). "
             "O totem busca paciente por CPF: o token dele deve ser diferente do "
             "da TV, que fica exposta na recepção. Em branco: vale o da TV.")
    gz_painel_token = fields.Char(
        "Token do Painel (TV)",
        default=lambda self: _gerar_token_painel(),
        copy=False,
        help="Token de segurança da URL do painel de chamada. A URL da TV "
             "fica: /clinica/painel/<id_da_filial>/<token>. Sem o token "
             "correto, a página não abre — impede que estranhos vejam a "
             "fila de pacientes de fora da clínica (LGPD).",
    )

    gz_painel_logo = fields.Binary(
        "Logo do Painel de Chamada",
        help="Aparece no cabeçalho da tela de chamada (TV da recepção).",
    )
    gz_painel_frase = fields.Char(
        "Frase do Painel",
        help="Texto que aparece ao lado do logo no cabeçalho da tela de chamada.",
    )
    gz_painel_youtube_url = fields.Char(
        "Link do YouTube (Painel)",
        help="Link de um vídeo ou canal do YouTube pra exibir na tela de "
             "chamada. Deixe em branco pra não exibir vídeo — nesse caso "
             "só aparece nome do paciente e consultório.",
    )

    # ── Cores do Painel de Chamada ──
    gz_painel_cor_fundo = fields.Char(
        "Cor de Fundo", default="#0b1f33",
        help="Cor de fundo geral da tela de chamada (formato hexadecimal, ex: #0b1f33).",
    )
    gz_painel_cor_cabecalho = fields.Char(
        "Cor do Cabeçalho", default="#123049",
        help="Cor de fundo da faixa superior (onde ficam logo e frase).",
    )
    gz_painel_cor_destaque = fields.Char(
        "Cor de Destaque", default="#7fd8c9",
        help="Cor usada na chamada atual (piscando) e no rodapé.",
    )
    gz_painel_cor_texto = fields.Char(
        "Cor do Texto", default="#eef3f8",
        help="Cor principal do texto sobre o fundo escuro.",
    )
    gz_painel_voz = fields.Boolean(
        "Chamar por voz", default=True,
        help="A TV fala o nome abreviado e o destino do paciente chamado "
             "(ex.: \"Maria S. Consultório 2.\"), duas vezes, depois do som "
             "de alerta. Usa a voz do próprio navegador, sem custo.")
    gz_painel_rodape = fields.Char(
        "Frase do rodapé",
        default="AGUARDANDO! FIQUE ATENTO E ACOMPANHE O PAINEL — VOCÊ SERÁ "
                "CHAMADO PRIMEIRO PARA A TRIAGEM E DEPOIS PARA A CONSULTA",
        help="Texto que corre no rodapé da TV da sala de espera.")

    # ── Personalização do painel da TV e do totem (26/09/2026) ──
    # Regra: campo EM BRANCO = aparência de hoje. Nada muda até alguém
    # preencher, e cada unidade ajusta só o que quiser.
    gz_painel_titulo_medico = fields.Char(
        "Título da fila médica",
        help="Em branco: CONSULTÓRIO MÉDICO.",
    )
    gz_painel_titulo_odonto = fields.Char(
        "Título da fila odontológica",
        help="Em branco: CONSULTÓRIO ODONTOLÓGICO.",
    )
    gz_painel_cor_rodape = fields.Char(
        "Cor da barra do rodapé",
        help="Em branco: usa a cor de destaque.",
    )
    gz_painel_cor_rodape_texto = fields.Char(
        "Cor do texto do rodapé",
        help="Em branco: azul-escuro.",
    )
    gz_painel_cor_relogio = fields.Char(
        "Cor de fundo do relógio",
        help="Em branco: azul-escuro.",
    )
    gz_painel_cor_tabela = fields.Char(
        "Cor das linhas da fila",
        help="Em branco: branco e cinza-claro alternados.",
    )
    gz_painel_cor_tabela_texto = fields.Char(
        "Cor do texto da fila",
        help="Em branco: azul-escuro.",
    )
    gz_checkin_logo = fields.Binary(
        "Logo do totem",
        help="Em branco: usa o logo do painel ou da empresa.",
    )
    gz_checkin_titulo_barra = fields.Char(
        "Texto da barra superior",
        help="Em branco: o nome da empresa.",
    )
    gz_checkin_boas_vindas = fields.Char(
        "Título de boas-vindas",
        help="Em branco: Bem-vindo.",
    )
    gz_checkin_instrucao = fields.Char(
        "Instrução",
        help="Em branco: Digite seu CPF para confirmar a chegada.",
    )
    gz_checkin_texto_botao = fields.Char(
        "Texto do botão",
        help="Em branco: Continuar.",
    )
    gz_checkin_texto_abaixo = fields.Char(
        "Texto abaixo do botão",
        help="Opcional: aparece só se preenchido (ex.: um aviso ou telefone).",
    )
    gz_checkin_cor_fundo = fields.Char(
        "Cor de fundo do totem",
        help="Em branco: usa o fundo do painel.",
    )
    gz_checkin_cor_barra = fields.Char(
        "Cor da barra superior do totem",
        help="Em branco: usa o cabeçalho do painel.",
    )
    gz_checkin_cor_tecla = fields.Char(
        "Cor das teclas",
        help="Em branco: usa o cabeçalho do painel.",
    )
    gz_checkin_cor_texto = fields.Char(
        "Cor do texto do totem",
        help="Em branco: usa o texto do painel.",
    )
    gz_painel_cor_botao = fields.Char(
        "Cor do Botão",
        help="Cor dos botões principais do auto check-in (Continuar, "
             "Confirmar chegada). Em branco: usa a cor de destaque.",
    )
    gz_painel_som = fields.Binary(
        "Alerta Sonoro (WAV)",
        help="Arquivo .WAV reproduzido quando um paciente é chamado no painel. "
             "Recomendado: curto (1-3 segundos), formato WAV mono 44100Hz.",
    )
    gz_painel_som_nome = fields.Char("Nome do Arquivo de Som", help="Nome do arquivo de som tocado ao chamar o paciente.")

    # ── Configurações gerais da clínica ──
    gz_habilitar_financeiro = fields.Boolean(
        "Habilitar Módulo Financeiro",
        default=False,
        help="Quando ativado, exibe campos de valor, desconto e "
             "faturamento nos planos de tratamento, consultas e "
             "procedimentos. Desativado por padrão — a clínica pode "
             "operar sem controle financeiro e ativar quando estiver "
             "pronta.",
    )

    gz_validar_agenda_profissional = fields.Boolean(
        "Validar agenda do profissional",
        default=False,
        help="Quando ativado, o sistema só permite agendar consultas "
             "dentro da disponibilidade semanal cadastrada para cada "
             "profissional.\n\n"
             "IMPORTANTE: ative apenas DEPOIS de cadastrar a "
             "disponibilidade de todos os profissionais ativos. Com a "
             "validação ligada e agenda vazia, nenhum agendamento "
             "passa.\n\n"
             "As demais proteções (profissional ausente, horário já "
             "ocupado, consultório ocupado) funcionam sempre, "
             "independente desta opção — são erros operacionais, não "
             "regra de agenda.",
    )

    # ── Multi-empresa ──
    codigo_filial = fields.Char(
        "Código da Filial",
        size=6,
        help="Sigla curta da unidade (ex: COC para Cocal, CRI para Criciúma). "
             "Usada como prefixo em todos os documentos gerados: "
             "CON/COC/2026/0001, ATE/COC/2026/0001, etc.",
    )

    def _get_gz_codigo_filial(self):
        """Retorna o código da filial pra prefixar sequências. Se não estiver
        configurado, usa as 3 primeiras letras do nome da company (maiúsculas)
        como fallback — evita conflito com sistema recém-instalado."""
        self.ensure_one()
        if self.codigo_filial:
            return self.codigo_filial.upper()
        # Fallback: 3 primeiras letras do nome, sem acentos, maiúsculo
        nfkd = unicodedata.normalize("NFKD", self.name or "SEM")
        limpo = "".join(c for c in nfkd if not unicodedata.combining(c))
        return "".join(c for c in limpo.upper() if c.isalnum())[:3] or "SEM"

    def gz_gerar_codigo_documento(self, sequence_code, prefixo_tipo):
        """Gera código de documento com identificação da filial.

        Formato: {TIPO}/{FILIAL}/{ANO}/{NUM}
        Ex: CON/COC/2026/0001, ATE/CRI/2026/0007

        Args:
            sequence_code: código da sequência Odoo (ex: 'gz.clinica.consulta')
            prefixo_tipo: sigla do documento (ex: 'CON', 'ATE', 'EXA', 'REC')

        Returns:
            String no formato TIPO/FILIAL/ANO/SEQ, ou 'Novo' se falhar.
        """
        self.ensure_one()
        num = self.env["ir.sequence"].next_by_code(sequence_code)
        if not num:
            return "Novo"
        # A sequência retorna algo tipo "CON/2026/0001" (com prefixo antigo).
        # Extraímos só a parte numérica final e reconstruímos com filial.
        codigo_filial = self._get_gz_codigo_filial()
        partes = num.split("/")
        ano = partes[-2] if len(partes) >= 2 else ""
        seq = partes[-1]
        return f"{prefixo_tipo}/{codigo_filial}/{ano}/{seq}"

    def _gz_fuso(self):
        """Fuso da filial, como `pytz` timezone (upgrade clínico, 12/10/2026).

        O fuso do parceiro da empresa; sem ele, America/Sao_Paulo. É a
        fonte única do fuso de agenda, régua, MCP e .ics — o do usuário
        logado não entra: duas pessoas da mesma filial com navegadores em
        fusos diferentes precisam ver a mesma hora.

        Chamado num conjunto vazio, vale a empresa ativa. Delega a
        `odoo.addons.gz_base.hoje.fuso` (ARQ-1, pacote B3).
        """
        # ARQ-1 (pacote B3): a regra mora no gz_base (os financeiros também a alcançam); um fuso
        # inválido no cadastro cai no padrão em vez de derrubar a agenda da unidade.
        return fuso_da_unidade(self.env, self[:1] or self.env.company)

    def _gz_hoje(self):
        """Data de hoje no fuso da filial (motor da agenda, T1a).

        `fields.Date.context_today` usa o fuso do USUÁRIO: perto da
        meia-noite, quem opera com o navegador em UTC veria "amanhã" e a
        grade de hoje sumiria. Chamado num conjunto vazio, vale a empresa
        ativa (mesma regra de `_gz_fuso`). Delega a `odoo.addons.gz_base.hoje.hoje` (ARQ-1).
        """
        return hoje_da_unidade(self.env, self[:1] or self.env.company)


class ResConfigSettings(models.TransientModel):
    """Estende a tela de Configurações nativa do Odoo com um bloco
    próprio da Clínica — aparece na lista de apps (junto de CRM,
    Vendas, etc). A view usa inherit_id + xpath (NUNCA substitui a
    view padrão), então o /odoo/settings continua funcionando."""
    _inherit = "res.config.settings"

    gz_painel_logo = fields.Binary(related="company_id.gz_painel_logo", readonly=False)
    gz_painel_token = fields.Char(related="company_id.gz_painel_token", readonly=False)
    gz_checkin_token = fields.Char(related="company_id.gz_checkin_token", readonly=False)
    gz_checkin_url = fields.Char("Endereço do totem", compute="_compute_gz_checkin_url")

    def _compute_gz_checkin_url(self):
        for rec in self:
            empresa = rec.company_id
            token = (empresa.gz_checkin_token or empresa.gz_painel_token or "").strip()
            rec.gz_checkin_url = "%s/clinica/autocheckin/%s%s" % (
                empresa.get_base_url(), empresa.id, ("?token=%s" % token) if token else "")
    gz_painel_frase = fields.Char(related="company_id.gz_painel_frase", readonly=False)
    gz_painel_youtube_url = fields.Char(
        related="company_id.gz_painel_youtube_url", readonly=False
    )
    gz_painel_cor_fundo = fields.Char(
        related="company_id.gz_painel_cor_fundo", readonly=False
    )
    gz_painel_cor_cabecalho = fields.Char(
        related="company_id.gz_painel_cor_cabecalho", readonly=False
    )
    gz_painel_cor_destaque = fields.Char(
        related="company_id.gz_painel_cor_destaque", readonly=False
    )
    gz_painel_cor_texto = fields.Char(
        related="company_id.gz_painel_cor_texto", readonly=False
    )
    gz_painel_cor_botao = fields.Char(
        related="company_id.gz_painel_cor_botao", readonly=False
    )
    gz_painel_voz = fields.Boolean(
        related="company_id.gz_painel_voz", readonly=False
    )
    gz_painel_titulo_medico = fields.Char(related="company_id.gz_painel_titulo_medico", readonly=False)
    gz_painel_titulo_odonto = fields.Char(related="company_id.gz_painel_titulo_odonto", readonly=False)
    gz_painel_cor_rodape = fields.Char(related="company_id.gz_painel_cor_rodape", readonly=False)
    gz_painel_cor_rodape_texto = fields.Char(related="company_id.gz_painel_cor_rodape_texto", readonly=False)
    gz_painel_cor_relogio = fields.Char(related="company_id.gz_painel_cor_relogio", readonly=False)
    gz_painel_cor_tabela = fields.Char(related="company_id.gz_painel_cor_tabela", readonly=False)
    gz_painel_cor_tabela_texto = fields.Char(related="company_id.gz_painel_cor_tabela_texto", readonly=False)
    gz_checkin_logo = fields.Binary(related="company_id.gz_checkin_logo", readonly=False)
    gz_checkin_titulo_barra = fields.Char(related="company_id.gz_checkin_titulo_barra", readonly=False)
    gz_checkin_boas_vindas = fields.Char(related="company_id.gz_checkin_boas_vindas", readonly=False)
    gz_checkin_instrucao = fields.Char(related="company_id.gz_checkin_instrucao", readonly=False)
    gz_checkin_texto_botao = fields.Char(related="company_id.gz_checkin_texto_botao", readonly=False)
    gz_checkin_texto_abaixo = fields.Char(related="company_id.gz_checkin_texto_abaixo", readonly=False)
    gz_checkin_cor_fundo = fields.Char(related="company_id.gz_checkin_cor_fundo", readonly=False)
    gz_checkin_cor_barra = fields.Char(related="company_id.gz_checkin_cor_barra", readonly=False)
    gz_checkin_cor_tecla = fields.Char(related="company_id.gz_checkin_cor_tecla", readonly=False)
    gz_checkin_cor_texto = fields.Char(related="company_id.gz_checkin_cor_texto", readonly=False)
    gz_painel_rodape = fields.Char(
        related="company_id.gz_painel_rodape", readonly=False
    )
    gz_painel_som = fields.Binary(
        related="company_id.gz_painel_som", readonly=False
    )
    gz_painel_som_nome = fields.Char(
        related="company_id.gz_painel_som_nome", readonly=False
    )
    gz_habilitar_financeiro = fields.Boolean(
        related="company_id.gz_habilitar_financeiro", readonly=False,
    )
    gz_validar_agenda_profissional = fields.Boolean(
        related="company_id.gz_validar_agenda_profissional", readonly=False,
    )

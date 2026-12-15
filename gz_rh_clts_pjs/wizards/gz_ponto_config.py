# -*- coding: utf-8 -*-
"""Configuração da Secullum como wizard PRÓPRIO.

Por que não `res.config.settings`: aquele modelo, ao abrir em tela
cheia, arrasta a barra de navegação global do Odoo (Definições
gerais, Usuários e Empresas). Para três campos de uma clínica
pequena, isso confunde — parecia que o menu do ponto levava às
configurações do Odoo inteiro.

Este wizard lê e grava os MESMOS `ir.config_parameter` que a versão
anterior usava, então nada muda no resto do sistema — só a tela fica
isolada, com os campos e o botão Salvar, e nada mais.
"""
from odoo import _, api, fields, models


class GzPontoConfig(models.TransientModel):
    _name = "gz.rh.ponto.config"
    _description = "Configuração do Ponto (Secullum)"

    gz_pontoweb_ativo = fields.Boolean(
        string="Importar ponto da Secullum")
    gz_pontoweb_usuario = fields.Char(string="Usuário Secullum")
    gz_pontoweb_senha = fields.Char(string="Senha Secullum")
    gz_pontoweb_banco = fields.Char(
        string="Banco desta empresa",
        help="Identificador do banco na Secullum, para a empresa "
             "ativa. Use 'Testar conexão' para descobrir quais existem.")
    company_id = fields.Many2one(
        "res.company", string="Empresa",
        default=lambda s: s.env.company, readonly=True)

    # --- Exportação Domínio Sistemas ---
    gz_dominio_empresa = fields.Char(
        string="Código desta empresa na Domínio",
        help="Código da empresa no sistema da contabilidade. Vai nas "
             "posições finais de cada linha do TXT.")
    gz_dominio_rubrica_he50 = fields.Char(string="Rubrica HE 50%")
    gz_dominio_rubrica_he100 = fields.Char(string="Rubrica HE 100%")
    gz_dominio_rubrica_noturno = fields.Char(
        string="Rubrica adicional noturno")
    gz_dominio_rubrica_faltas = fields.Char(
        string="Rubrica faltas/atrasos")

    # ── Hora extra: teto mensal e modo do limite ──────────────────
    gz_limite_extra_mes = fields.Float(
        string="Teto mensal de horas extras", default=0.0,
        help="Total de extras na competência a partir do qual o "
             "sistema avisa. O limite diário sozinho não vê "
             "habitualidade: quinze dias com 1h50 passam pelo teto "
             "de 2h todos os dias e somam 27h no mês — e é a soma "
             "que a fiscalização olha. Zero desliga.")
    gz_extra_acima_do_limite = fields.Selection(
        [("alerta", "Apenas avisar"),
         ("bloqueia", "Não contar sem aprovação individual")],
        string="Acima do limite diário", default="alerta",
        help="Avisar: a hora entra no total e o sistema alerta — "
             "nunca corta hora devida.\n\n"
             "Não contar sem aprovação: a hora que passa do limite "
             "fica em 'aguardando aprovação' até o gestor decidir. "
             "Nada é perdido; só não vai para a folha sozinho. Dá "
             "dente ao limite sem virar corte.")
    gz_impares_para_atividade = fields.Integer(
        string="Criar atividade a partir de (dias ímpares)", default=3,
        help="Batidas ímpares acumuladas que fazem o cron noturno "
             "abrir uma tarefa para o gestor. Zero desliga.")
    gz_noturno_pareia_saida_apos = fields.Float(
        string="Parear saída depois de", default=20.0,
        help="Heurística do turno que cruza a meia-noite: saída "
             "registrada a partir desta hora é candidata a pertencer "
             "ao dia anterior.")
    gz_noturno_pareia_entrada_antes = fields.Float(
        string="…com entrada antes de", default=8.0,
        help="E a entrada do dia seguinte antes desta hora fecha o "
             "par. Ajuste se a escala de plantão de vocês tiver "
             "outro perfil.")
    # ── Saúde ocupacional e férias ────────────────────────────────
    gz_aso_validade_dias = fields.Integer(
        string="Validade do ASO (dias)", default=365,
        help="A NR-7 manda periodicidade anual como regra geral, mas "
             "atividade de risco pode exigir semestral. Vale para "
             "ASOs novos; os já emitidos mantêm a validade gravada.")
    gz_aso_alerta_dias = fields.Integer(
        string="Alertar ASO vencendo em (dias)", default=30)
    gz_ferias_alerta_dias = fields.Integer(
        string="Alertar férias vencendo em (dias)", default=60,
        help="O período concessivo é de 12 meses por lei (art. 134) "
             "e não muda aqui — o que se ajusta é com quanta "
             "antecedência o sistema avisa.")
    # ── Fechamento PJ ─────────────────────────────────────────────
    gz_holerite_tolerancia = fields.Float(
        string="Tolerância do holerite (R$)", default=0.01,
        help="Diferença entre o holerite da contabilidade e a folha "
             "apurada abaixo da qual os dois são considerados o mesmo "
             "valor. Um centavo cobre arredondamento de VT e VR.")
    gz_pj_nota_janela_dias = fields.Integer(
        string="Aceitar nota até (dias após a competência)",
        default=45,
        help="Quanto tempo depois do início da competência uma "
             "NFS-e ainda é considerada daquele mês. Prestador que "
             "emite no dia 10 do mês seguinte continua casando.")
    gz_pj_contrato_alerta_dias = fields.Integer(
        string="Alertar contrato PJ vencendo em (dias)", default=30)
    gz_banco_alerta_meses = fields.Integer(
        string="Banco de horas: varrer últimos (meses)", default=3,
        help="Quanto histórico o painel percorre atrás de saldo com "
             "pendência legal.")
    gz_limite_extra_dia = fields.Float(
        string="Alertar acima de (horas/dia)", default=2.0,
        help="Limite diário de hora extra a partir do qual o sistema "
             "avisa. O padrão 2h é o do art. 59 caput da CLT. "
             "Numa equipe que faz extra por exceção, compensa em "
             "seguida e tem acordo assinado, subir este número evita "
             "que o aviso apareça no caso já conhecido. Zero desliga "
             "o alerta.\n\n"
             "Subir o limite NÃO legaliza o excesso — só silencia o "
             "aviso. O que a lei permite continua sendo o que a lei "
             "permite.")
    gz_exigir_aprovacao_extra = fields.Boolean(
        string="Exigir aprovação de hora extra",
        help="Ligado, só as horas extras aprovadas pelo gestor entram "
             "no fechamento e na folha. Desligado (padrão), todo "
             "saldo positivo vira extra automaticamente — o "
             "comportamento anterior.")
    gz_pj_tolerancia = fields.Float(
        string="Tolerância de diferença (R$)", default=0.05,
        help="Nota × apurado dentro disto pode ser aceito com "
             "motivo; acima, é divergência.")

    @api.model
    def default_get(self, campos):
        res = super().default_get(campos)
        Param = self.env["ir.config_parameter"].sudo()
        res["gz_pontoweb_ativo"] = Param.get_param(
            "gz_rh.pontoweb_ativo") in ("True", "1", "true")
        res["gz_pontoweb_usuario"] = Param.get_param(
            "gz_rh.pontoweb_usuario", "")
        # Senha mascarada — não trazer a real para o formulário.
        if Param.get_param("gz_rh.pontoweb_senha"):
            res["gz_pontoweb_senha"] = "******"
        res["gz_pontoweb_banco"] = Param.get_param(
            "gz_rh.pontoweb_banco_%s" % self.env.company.id, "")
        res["gz_dominio_empresa"] = Param.get_param(
            "gz_rh.dominio_empresa_%s" % self.env.company.id, "")
        for r in ("he50", "he100", "noturno", "faltas"):
            res["gz_dominio_rubrica_%s" % r] = Param.get_param(
                "gz_rh.dominio_rubrica_%s" % r, "")
        res["gz_pj_tolerancia"] = float(Param.get_param(
            "gz_rh.pj_tolerancia", "0.05"))
        res["gz_exigir_aprovacao_extra"] = Param.get_param(
            "gz_rh.exigir_aprovacao_extra") in ("True", "1", "true")
        # Leitura pelo `gz.rh.config`: o padrão de cada chave mora
        # lá, e repeti-lo aqui seria um segundo lugar para divergir.
        Cfg = self.env["gz.rh.config"]
        res["gz_limite_extra_dia"] = Cfg.gz_get("gz_rh.limite_extra_dia")
        res["gz_limite_extra_mes"] = Cfg.gz_get("gz_rh.limite_extra_mes")
        res["gz_extra_acima_do_limite"] = Cfg.gz_get("gz_rh.extra_acima_do_limite")
        res["gz_impares_para_atividade"] = Cfg.gz_get("gz_rh.impares_para_atividade")
        res["gz_noturno_pareia_saida_apos"] = Cfg.gz_get("gz_rh.noturno_pareia_saida_apos")
        res["gz_noturno_pareia_entrada_antes"] = Cfg.gz_get("gz_rh.noturno_pareia_entrada_antes")
        res["gz_aso_validade_dias"] = Cfg.gz_get("gz_rh.aso_validade_dias")
        res["gz_aso_alerta_dias"] = Cfg.gz_get("gz_rh.aso_alerta_dias")
        res["gz_ferias_alerta_dias"] = Cfg.gz_get("gz_rh.ferias_alerta_dias")
        res["gz_pj_nota_janela_dias"] = Cfg.gz_get("gz_rh.pj_nota_janela_dias")
        res["gz_holerite_tolerancia"] = Cfg.gz_get(
            "gz_rh.holerite_tolerancia")
        res["gz_pj_contrato_alerta_dias"] = Cfg.gz_get("gz_rh.pj_contrato_alerta_dias")
        res["gz_banco_alerta_meses"] = Cfg.gz_get("gz_rh.banco_alerta_meses")
        return res

    def action_salvar(self):
        self.ensure_one()
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.pontoweb_ativo",
                        "True" if self.gz_pontoweb_ativo else "False")
        Param.set_param("gz_rh.pontoweb_usuario",
                        self.gz_pontoweb_usuario or "")
        # Só grava a senha se mudou (não regravar a máscara).
        if self.gz_pontoweb_senha and self.gz_pontoweb_senha != "******":
            Param.set_param("gz_rh.pontoweb_senha", self.gz_pontoweb_senha)
        Param.set_param(
            "gz_rh.pontoweb_banco_%s" % self.company_id.id,
            self.gz_pontoweb_banco or "")
        Param.set_param(
            "gz_rh.dominio_empresa_%s" % self.company_id.id,
            (self.gz_dominio_empresa or "").strip())
        Param.set_param("gz_rh.dominio_rubrica_he50",
                        (self.gz_dominio_rubrica_he50 or "").strip())
        Param.set_param("gz_rh.dominio_rubrica_he100",
                        (self.gz_dominio_rubrica_he100 or "").strip())
        Param.set_param("gz_rh.dominio_rubrica_noturno",
                        (self.gz_dominio_rubrica_noturno or "").strip())
        Param.set_param("gz_rh.dominio_rubrica_faltas",
                        (self.gz_dominio_rubrica_faltas or "").strip())
        Param.set_param("gz_rh.pj_tolerancia",
                        str(self.gz_pj_tolerancia or 0.05))
        Param.set_param(
            "gz_rh.exigir_aprovacao_extra",
            "True" if self.gz_exigir_aprovacao_extra else "False")
        Param.set_param("gz_rh.limite_extra_dia",
                        str(max(0.0, self.gz_limite_extra_dia or 0.0)))
        Param.set_param("gz_rh.limite_extra_mes", str(self.gz_limite_extra_mes or 0))
        Param.set_param("gz_rh.extra_acima_do_limite", str(self.gz_extra_acima_do_limite or ""))
        Param.set_param("gz_rh.impares_para_atividade", str(self.gz_impares_para_atividade or 0))
        Param.set_param("gz_rh.noturno_pareia_saida_apos", str(self.gz_noturno_pareia_saida_apos or 0))
        Param.set_param("gz_rh.noturno_pareia_entrada_antes", str(self.gz_noturno_pareia_entrada_antes or 0))
        Param.set_param("gz_rh.aso_validade_dias", str(self.gz_aso_validade_dias or 0))
        Param.set_param("gz_rh.aso_alerta_dias", str(self.gz_aso_alerta_dias or 0))
        Param.set_param("gz_rh.ferias_alerta_dias", str(self.gz_ferias_alerta_dias or 0))
        Param.set_param("gz_rh.pj_nota_janela_dias", str(self.gz_pj_nota_janela_dias or 0))
        Param.set_param("gz_rh.holerite_tolerancia",
                        str(self.gz_holerite_tolerancia or 0.01))
        Param.set_param("gz_rh.pj_contrato_alerta_dias", str(self.gz_pj_contrato_alerta_dias or 0))
        Param.set_param("gz_rh.banco_alerta_meses", str(self.gz_banco_alerta_meses or 0))

        # Os totais do fechamento são stored e dependem destes
        # parâmetros — que não entram no @api.depends. Sem este
        # empurrão, salvar a configuração não mudaria os números.
        if "gz.ponto.fechamento" in self.env:
            self.env["gz.ponto.fechamento"].gz_recomputar_por_config()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Configuração do Ponto"),
                "message": _("Configuração salva."),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_gz_testar_pontoweb(self):
        """Autentica e lista os bancos — para descobrir o identificador."""
        self.ensure_one()
        # Grava usuário/senha antes de testar, senão testa o antigo.
        self.action_salvar()
        return self.env["gz.pontoweb.client"].sudo().gz_testar_conexao()

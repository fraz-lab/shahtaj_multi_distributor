# -*- coding: utf-8 -*-
"""HQ wizard: create a field worker and attribute it to one distributor."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ShahtajHqCreateFieldWorkerWizard(models.TransientModel):
    _name = 'shahtaj.hq.create.field.worker.wizard'
    _description = 'Create HQ Field Worker'

    distributor_id = fields.Many2one(
        'res.company',
        string='Distributor',
        required=True,
        domain="[('shahtaj_is_distributor_company', '=', True), ('active', '=', True)]",
    )
    role = fields.Selection(
        [
            ('order_booker', 'Order Booker'),
            ('delivery_man', 'Delivery Man'),
        ],
        string='Role',
        required=True,
        default='order_booker',
    )
    name = fields.Char(string='Full Name', required=True)
    login = fields.Char(
        string='Login / Phone',
        required=True,
        help='Username for login. Upper and lower case are treated as the same.',
    )
    password = fields.Char(string='Password', required=True)
    shahtaj_employee_code = fields.Char(string='Employee Code (optional)')

    @api.constrains('login')
    def _check_login_unique(self):
        Users = self.env['res.users']
        for wizard in self:
            login = Users._shahtaj_normalize_login(wizard.login)
            if login and Users._shahtaj_login_conflict(login):
                raise UserError(_('Login "%s" is already used.', wizard.login))

    def action_create_field_worker(self):
        self.ensure_one()
        self.env['res.company'].shahtaj_hq_create_field_worker({
            'distributor_id': self.distributor_id.id,
            'role': self.role,
            'name': self.name,
            'login': self.login,
            'password': self.password,
            'employee_code': self.shahtaj_employee_code,
        })
        return self.env['res.users']._shahtaj_hq_field_network_action()

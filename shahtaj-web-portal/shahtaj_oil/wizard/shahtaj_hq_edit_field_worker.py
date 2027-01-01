# -*- coding: utf-8 -*-
"""HQ wizard: edit a field worker and keep Dist attribution explicit."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ShahtajHqEditFieldWorkerWizard(models.TransientModel):
    _name = 'shahtaj.hq.edit.field.worker.wizard'
    _description = 'Edit HQ Field Staff'

    worker_id = fields.Many2one(
        'res.users',
        string='Field Staff',
        required=True,
        ondelete='cascade',
        context={'active_test': False, 'shahtaj_hq_field_staff': True},
    )
    distributor_id = fields.Many2one(
        'res.company',
        string='Distributor',
        required=True,
        domain="[('shahtaj_is_distributor_company', '=', True)]",
        context={'active_test': False},
    )
    name = fields.Char(string='Full Name', required=True)
    login = fields.Char(
        string='Login / Phone',
        required=True,
        help='Username for login. Upper and lower case are treated as the same.',
    )
    password = fields.Char(
        string='New Password',
        help='Leave empty to keep the current password.',
    )
    shahtaj_employee_code = fields.Char(string='Employee Code (optional)')
    role_label = fields.Char(string='Role', readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        worker_id = values.get('worker_id') or self.env.context.get('default_worker_id')
        if worker_id:
            worker = self.env['res.users'].sudo().with_context(active_test=False).browse(
                int(worker_id)
            ).exists()
            if worker:
                values.update({
                    'worker_id': worker.id,
                    'distributor_id': worker.company_id.id,
                    'name': worker.name,
                    'login': worker.login,
                    'shahtaj_employee_code': worker.shahtaj_employee_code or '',
                    'role_label': (
                        'Order Booker' if worker.shahtaj_is_order_booker else 'Delivery Man'
                    ),
                })
        return values

    @api.constrains('login')
    def _check_login_unique(self):
        Users = self.env['res.users']
        for wizard in self:
            login = Users._shahtaj_normalize_login(wizard.login)
            if login and Users._shahtaj_login_conflict(login, exclude_ids=wizard.worker_id.ids):
                raise UserError(_('Login "%s" is already used.', wizard.login))

    def action_save_field_worker(self):
        self.ensure_one()
        self.env['res.users'].shahtaj_hq_update_field_worker(self.worker_id.id, {
            'distributor_id': self.distributor_id.id,
            'name': self.name,
            'login': self.login,
            'password': self.password or '',
            'employee_code': self.shahtaj_employee_code,
        })
        return self.env['res.users']._shahtaj_hq_field_network_action()

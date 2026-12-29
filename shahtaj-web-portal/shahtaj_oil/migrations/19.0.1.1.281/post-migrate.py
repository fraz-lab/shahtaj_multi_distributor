# -*- coding: utf-8 -*-
"""Backfill sales attribution after order-booker field became independently stored.

Uses SQL so confirmed orders are updated without hitting sale.order write guards.

- Visit orders → attribution = order_booker, booker from visit when missing
- Orders that already have a booker id → order_booker
- Direct shop orders with no booker → distributor-generated
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # 1) Visit-linked: always order_booker; fill booker from visit when empty.
    cr.execute("""
        UPDATE sale_order so
           SET shahtaj_attribution = 'order_booker',
               shahtaj_order_booker_id = COALESCE(
                   so.shahtaj_order_booker_id,
                   v.order_booker_id
               )
          FROM shahtaj_visit v
         WHERE so.shahtaj_visit_id = v.id
           AND (
                so.shahtaj_attribution IS NULL
             OR so.shahtaj_order_booker_id IS NULL
           )
    """)
    _logger.info(
        'shahtaj attribution migrate: %s visit orders updated',
        cr.rowcount,
    )

    # 2) Already has booker, no attribution yet.
    cr.execute("""
        UPDATE sale_order
           SET shahtaj_attribution = 'order_booker'
         WHERE shahtaj_order_booker_id IS NOT NULL
           AND shahtaj_attribution IS NULL
    """)
    _logger.info(
        'shahtaj attribution migrate: %s booker-credit orders tagged',
        cr.rowcount,
    )

    # 3) Direct shop orders (no visit, not walk-in) without booker → distributor.
    cr.execute("""
        UPDATE sale_order so
           SET shahtaj_attribution = 'distributor'
          FROM res_partner p
         WHERE so.partner_id = p.id
           AND so.shahtaj_visit_id IS NULL
           AND COALESCE(so.shahtaj_is_walk_in, FALSE) = FALSE
           AND COALESCE(p.is_shahtaj_shop, FALSE) = TRUE
           AND so.shahtaj_order_booker_id IS NULL
           AND so.shahtaj_attribution IS NULL
    """)
    _logger.info(
        'shahtaj attribution migrate: %s direct orders tagged distributor',
        cr.rowcount,
    )

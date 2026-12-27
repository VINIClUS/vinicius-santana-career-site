"""Grey jersey T-shirt: a CC0 MakeHuman shirt, cut by the wardrobe's tailoring stage from its type table."""
import numpy as np
from wardrobe import *

LICENCE = "CC0"
SOURCE = dict(kind="library", author="Elvaerwyn", url="http://www.makehumancommunity.org/node/1416", licence=LICENCE,
              credit="Makehuman edited by Elvaerwyn")
LIBRARY = "source/elvs_crude_t-shirt_male.mhclo"             # fitted by MPFB, then refined and tailored
CUT = dict(TYPES["tshirt"])
OVER_LOWER = 0.014                                          # a long hem: posed cloth clears hips and thighs
SLEEVES = True                                              # upper-arm skin is masked and tested too


def paint(m, info, trees):
    return knit_paint(m, info, trees, colour="7C7F84", thread="76797E", heather=0.055)


ID, OBJECT, MATERIAL, SLOT, LAYER, BUDGET = "tshirt_grey", "AV_TShirt", "AVM_TShirt", "upper_inner", 20, 10500
COLOUR, ROUGH, SHADER = "7C7F84", 0.72, dict(spec=0.25, sheen=0.3)
TUCK, EASE_CM, OFFSET_MM = "over", {"chest": 10.6, "waist": 16.9, "cuff": 4.0}, {"free": 7.0, "over_lower": 9.5, "max": 60}
CORRECTIVES = ("reference", "sit", "squat", "arms_up", "twist", "stride")


def gaps(z):
    return np.where(z < 1.07, 0.0085, 0.004), np.full(len(z), 1.0)

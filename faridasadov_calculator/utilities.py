"""Offline everyday utilities: fuel cost, IP subnets, passwords, and RNG."""

import ipaddress
import secrets
import string
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from ._calculators import (
    Numeric,
    boolean_input,
    decimal_input,
    integer_input,
    money,
    quantize,
)
from .errors import CalculatorError
from .number import DECIMAL_CONTEXT

MAX_RANDOM_COUNT = 10_000
MAX_RANDOM_BITS = 4096
MAX_PASSWORD_LENGTH = 1024


@dataclass(frozen=True, slots=True)
class FuelCostResult:
    """Fuel volume and cost estimate for a trip."""

    distance_km: Decimal
    fuel_consumed_liters: Decimal
    price_per_liter: Decimal
    total_cost: Decimal
    cost_per_km: Decimal


@dataclass(frozen=True, slots=True)
class SubnetInfo:
    """Useful address and capacity details for an IPv4 or IPv6 network."""

    network: str
    version: int
    network_address: str
    netmask: str
    prefix_length: int
    num_addresses: int
    usable_hosts: int
    first_host: str
    last_host: str
    broadcast_address: str | None


def calculate_fuel_cost(
    distance_km: Numeric,
    consumption_l_per_100km: Numeric,
    price_per_liter: Numeric,
) -> FuelCostResult:
    """Estimate fuel use and cost from distance and vehicle efficiency."""
    distance = decimal_input(distance_km, "distance_km", minimum=0)
    consumption = decimal_input(
        consumption_l_per_100km, "consumption_l_per_100km", minimum=0
    )
    price = decimal_input(price_per_liter, "price_per_liter", minimum=0)
    try:
        with localcontext(DECIMAL_CONTEXT):
            liters = distance * consumption / 100
            raw_cost = liters * price
            total = money(raw_cost)
            cost_per_km = (
                quantize(raw_cost / distance, Decimal("0.0001"))
                if distance > 0
                else Decimal(0)
            )
            rounded_liters = quantize(liters, Decimal("0.001"))
    except DecimalException as error:
        raise CalculatorError("overflow") from error
    return FuelCostResult(distance, rounded_liters, price, total, cost_per_km)


def subnet_info(address: str, *, strict: bool = False) -> SubnetInfo:
    """Summarize a CIDR network without iterating over its host addresses.

    Non-strict mode (the default) masks host bits to the containing network.
    IPv4 network/broadcast addresses are excluded from usable hosts for
    prefixes /30 and shorter. IPv4 /31-/32 and IPv6 /127-/128 follow the
    standard point-to-point/single-address host rules.
    """
    if not isinstance(address, str):
        raise CalculatorError(
            "calculator_input",
            parameter="address",
            expected="an IPv4 or IPv6 CIDR string",
        )
    if not isinstance(strict, bool):
        raise CalculatorError(
            "calculator_input", parameter="strict", expected="a boolean"
        )
    try:
        network = ipaddress.ip_network(address, strict=strict)
    except ValueError as error:
        raise CalculatorError(
            "calculator_input", parameter="address", expected="a valid CIDR network"
        ) from error

    count = network.num_addresses
    first = int(network.network_address)
    last = int(network[-1])
    if isinstance(network, ipaddress.IPv4Network):
        if network.prefixlen <= 30:
            usable = count - 2
            first += 1
            last -= 1
        else:
            usable = count
        broadcast = str(network.broadcast_address)
    else:
        if network.prefixlen <= 126:
            usable = count - 1
            first += 1
        else:
            usable = count
        broadcast = None
    address_type = (
        ipaddress.IPv4Address if network.version == 4 else ipaddress.IPv6Address
    )
    return SubnetInfo(
        network=str(network),
        version=network.version,
        network_address=str(network.network_address),
        netmask=str(network.netmask),
        prefix_length=network.prefixlen,
        num_addresses=count,
        usable_hosts=usable,
        first_host=str(address_type(first)),
        last_host=str(address_type(last)),
        broadcast_address=broadcast,
    )


def generate_password(
    length: int = 20,
    *,
    lowercase: bool = True,
    uppercase: bool = True,
    digits: bool = True,
    symbols: bool = False,
) -> str:
    """Generate a cryptographically strong password using the OS RNG.

    At least one character from each enabled class is guaranteed. At least
    one character class must be enabled, and lengths are limited to 8–1,024.
    """
    size = integer_input(length, "length", minimum=8, maximum=MAX_PASSWORD_LENGTH)
    use_lowercase = boolean_input(lowercase, "lowercase")
    use_uppercase = boolean_input(uppercase, "uppercase")
    use_digits = boolean_input(digits, "digits")
    use_symbols = boolean_input(symbols, "symbols")
    groups = [
        alphabet
        for enabled, alphabet in (
            (use_lowercase, string.ascii_lowercase),
            (use_uppercase, string.ascii_uppercase),
            (use_digits, string.digits),
            (use_symbols, "!@#$%^&*()-_=+[]{};:,.?"),
        )
        if enabled
    ]
    if not groups:
        raise CalculatorError(
            "calculator_input",
            parameter="character_classes",
            expected="at least one enabled class",
        )
    alphabet = "".join(groups)
    characters = [secrets.choice(group) for group in groups]
    characters.extend(secrets.choice(alphabet) for _ in range(size - len(characters)))
    secrets.SystemRandom().shuffle(characters)
    return "".join(characters)


def random_integers(minimum: int, maximum: int, *, count: int = 1) -> tuple[int, ...]:
    """Generate inclusive-range integers with an unbiased cryptographic RNG.

    A single range is limited to 4,096 bits and each call returns at most
    10,000 values to keep work and output bounded.
    """
    lower = integer_input(minimum, "minimum")
    upper = integer_input(maximum, "maximum")
    number_count = integer_input(count, "count", minimum=1, maximum=MAX_RANDOM_COUNT)
    if lower > upper:
        raise CalculatorError(
            "calculator_input", parameter="minimum", expected="no greater than maximum"
        )
    width = upper - lower + 1
    if width.bit_length() > MAX_RANDOM_BITS:
        raise CalculatorError(
            "calculator_input",
            parameter="range",
            expected=f"at most {MAX_RANDOM_BITS} bits",
        )
    return tuple(lower + secrets.randbelow(width) for _ in range(number_count))

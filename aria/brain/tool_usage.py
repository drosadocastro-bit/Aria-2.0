"""Classify hosted-tool accounting on a text-only request with no declared tools."""
from enum import Enum

from aria.brain.types import ErrorCode, ProviderError


class ToolCharge(Enum):
    UNKNOWN = "unknown"
    ZERO = "zero"
    POSITIVE = "positive"


def _count(value):
    if type(value) is not int or value < 0:
        raise ProviderError(ErrorCode.RESPONSE)
    return value


def _parts(obj, keys):
    if type(obj) is not dict:
        raise ProviderError(ErrorCode.RESPONSE)
    # Validate every known counter, including in incomplete or extended objects.
    known = {k:_count(obj[k]) for k in keys if k in obj}
    return known, set(obj) == set(keys)


def tool_charge(value):
    if type(value) is not dict or not value:
        return ToolCharge.UNKNOWN
    complete = set(value) == {"web_search","image_gen"}
    positive = False
    if "web_search" in value:
        counts, exact = _parts(value["web_search"], ("num_requests",))
        complete &= exact
        positive = bool(counts.get("num_requests"))
    if "image_gen" in value:
        image = value["image_gen"]
        if type(image) is not dict:
            raise ProviderError(ErrorCode.RESPONSE)
        required = {"input_tokens","output_tokens","total_tokens","input_tokens_details"}
        optional = {"cached_tokens","cached_tokens_details","output_tokens_details"}
        complete &= required <= image.keys() <= required | optional
        totals = {k:_count(image[k]) for k in ("input_tokens","output_tokens","total_tokens","cached_tokens") if k in image}
        positive |= any(totals.values())
        if {"input_tokens","output_tokens","total_tokens"} <= totals.keys():
            if totals["input_tokens"] + totals["output_tokens"] != totals["total_tokens"]:
                raise ProviderError(ErrorCode.RESPONSE)
        if "cached_tokens" in totals and "input_tokens" in totals and totals["cached_tokens"] > totals["input_tokens"]:
            raise ProviderError(ErrorCode.RESPONSE)
        details = {}
        for field, parent, names in (
            ("input_tokens_details","input_tokens",("text_tokens","image_tokens")),
            ("output_tokens_details","output_tokens",("text_tokens","image_tokens")),
            ("cached_tokens_details","cached_tokens",("cached_text_tokens","cached_image_tokens"))):
            if field not in image:
                continue
            parts, exact = _parts(image[field],names)
            details[field] = parts
            complete &= exact and parent in totals
            positive |= any(parts.values())
            if parent in totals and (sum(parts.values()) > totals[parent]
                                     or (set(parts) == set(names) and sum(parts.values()) != totals[parent])):
                raise ProviderError(ErrorCode.RESPONSE)
        inputs = details.get("input_tokens_details",{})
        cached = details.get("cached_tokens_details",{})
        for name in ("text_tokens","image_tokens"):
            if name in inputs and cached.get("cached_"+name,0) > inputs[name]:
                raise ProviderError(ErrorCode.RESPONSE)
    if not complete:
        return ToolCharge.UNKNOWN
    return ToolCharge.POSITIVE if positive else ToolCharge.ZERO

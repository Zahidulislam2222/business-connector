package com.mehzsolution.businessconnector.rules

import kotlinx.serialization.KSerializer
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.JsonDecoder
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

internal object ProblemFieldReader : KSerializer<ProblemField> {
    override val descriptor = PrimitiveSerialDescriptor("ProblemField", PrimitiveKind.STRING)

    override fun deserialize(decoder: Decoder): ProblemField {
        val value = (decoder as JsonDecoder).decodeJsonElement()
        val name = if (value is JsonObject) value["field"] else value
        return ProblemField(name?.jsonPrimitive?.content.orEmpty())
    }

    override fun serialize(encoder: Encoder, value: ProblemField) = encoder.encodeString(value.field)
}

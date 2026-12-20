"""TensorFlow/Keras model architectures for Structural/Room U-Net Segmentation and Symbol Classification."""

from typing import Tuple

import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers


def build_blueprint_unet(
    input_shape: Tuple[int, int, int] = (128, 128, 3),
    num_classes: int = 3,
    base_filters: int = 16,
) -> keras.Model:
    """
    Compact U-Net for Model 1 (Walls/Doors) & Model 2 (Room Segmentation).
    Outputs pixel-wise softmax probabilities over semantic classes (0=background, 1=wall, 2=room).
    """
    inputs = keras.Input(shape=input_shape, name="blueprint_image")

    def conv_block(x, filters: int, prefix: str):
        x = layers.Conv2D(filters, 3, padding="same", use_bias=False, name=f"{prefix}_c1")(x)
        x = layers.BatchNormalization(name=f"{prefix}_bn1")(x)
        x = layers.Activation("relu", name=f"{prefix}_relu1")(x)
        x = layers.Conv2D(filters, 3, padding="same", use_bias=False, name=f"{prefix}_c2")(x)
        x = layers.BatchNormalization(name=f"{prefix}_bn2")(x)
        x = layers.Activation("relu", name=f"{prefix}_relu2")(x)
        return x

    # Encoder
    e1 = conv_block(inputs, base_filters, "enc1")
    p1 = layers.MaxPooling2D(pool_size=(2, 2), name="pool1")(e1)

    e2 = conv_block(p1, base_filters * 2, "enc2")
    p2 = layers.MaxPooling2D(pool_size=(2, 2), name="pool2")(e2)

    # Bottleneck
    b = conv_block(p2, base_filters * 4, "bottleneck")

    # Decoder
    u2 = layers.UpSampling2D(size=(2, 2), name="up2")(b)
    u2 = layers.Concatenate(name="skip2")([u2, e2])
    d2 = conv_block(u2, base_filters * 2, "dec2")

    u1 = layers.UpSampling2D(size=(2, 2), name="up1")(d2)
    u1 = layers.Concatenate(name="skip1")([u1, e1])
    d1 = conv_block(u1, base_filters, "dec1")

    outputs = layers.Conv2D(num_classes, 1, activation="softmax", name="seg_probs")(d1)
    model = keras.Model(inputs=inputs, outputs=outputs, name="blueprint_unet")
    model.compile(
        optimizer=keras.optimizers.Adam(learning_rate=1e-3),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )
    return model


def build_symbol_classifier_cnn(
    input_shape: Tuple[int, int, int] = (32, 32, 3),
    num_classes: int = 6,
    backbone: str = "compact_cnn",
) -> keras.Model:
    """
    Model 3 & Model 4 Classifier for Industrial Equipment and Fire Safety Symbols.
    Supports offline-ready `compact_cnn` and `mobilenet_v2` (weights=None unless ImageNet enabled).
    """
    inputs = keras.Input(shape=input_shape, name="symbol_crop")

    if backbone == "mobilenet_v2" and input_shape[0] >= 32 and input_shape[1] >= 32:
        base = keras.applications.MobileNetV2(
            input_shape=input_shape,
            include_top=False,
            weights=None,
            alpha=0.5,
        )
        x = base(inputs)
    else:
        x = layers.Conv2D(24, 3, padding="same", use_bias=False, name="stem_conv")(inputs)
        x = layers.BatchNormalization(name="stem_bn")(x)
        x = layers.Activation("relu")(x)
        x = layers.MaxPooling2D()(x)

        x = layers.SeparableConv2D(48, 3, padding="same", use_bias=False, name="sep1")(x)
        x = layers.BatchNormalization(name="sep1_bn")(x)
        x = layers.Activation("relu")(x)
        x = layers.MaxPooling2D()(x)

        x = layers.SeparableConv2D(96, 3, padding="same", use_bias=False, name="sep2")(x)
        x = layers.BatchNormalization(name="sep2_bn")(x)
        x = layers.Activation("relu")(x)

    x = layers.GlobalAveragePooling2D(name="gap")(x)
    x = layers.Dropout(0.15)(x)
    outputs = layers.Dense(num_classes, activation="softmax", name="class_probs")(x)

    model = keras.Model(inputs=inputs, outputs=outputs, name=f"symbol_{backbone}")
    model.compile(
        optimizer=keras.optimizers.Adam(learning_rate=1e-3),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )
    return model

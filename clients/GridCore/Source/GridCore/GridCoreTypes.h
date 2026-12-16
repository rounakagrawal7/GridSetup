#pragma once

#include "CoreMinimal.h"

enum class EGridCoreMood : uint8
{
	Idle,
	Thinking,
	Speaking,
	Error
};

struct FGridCoreLandmark
{
	FString Name;
	FString Subtitle;
	FVector2D Position = FVector2D::ZeroVector;
	FLinearColor Color = FLinearColor(0.3f, 1.0f, 0.7f, 1.0f);
	float Radius = 34.0f;
};

#pragma once

#include "CoreMinimal.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "GameFramework/Actor.h"
#include "Materials/MaterialInterface.h"

namespace GridCoreVisuals
{
	inline UStaticMesh* BasicShape(const TCHAR* ShapeName)
	{
		const FString Path = FString::Printf(TEXT("/Engine/BasicShapes/%s.%s"), ShapeName, ShapeName);
		return LoadObject<UStaticMesh>(nullptr, *Path);
	}

	inline UMaterialInterface* GridMaterial(const TCHAR* MaterialName)
	{
		const FString Path = FString::Printf(TEXT("/Game/Grid/Materials/%s.%s"), MaterialName, MaterialName);
		if (UMaterialInterface* Material = LoadObject<UMaterialInterface>(nullptr, *Path))
		{
			return Material;
		}
		return LoadObject<UMaterialInterface>(
			nullptr,
			TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
	}

	inline UStaticMeshComponent* AddShape(
		AActor* Owner,
		USceneComponent* Parent,
		const TCHAR* ShapeName,
		UMaterialInterface* Material,
		const FVector& Location,
		const FRotator& Rotation = FRotator::ZeroRotator,
		const FVector& Scale = FVector(1.0f),
		bool bCastShadow = false)
	{
		if (!Owner)
		{
			return nullptr;
		}
		UStaticMeshComponent* Component = NewObject<UStaticMeshComponent>(Owner);
		Component->SetMobility(EComponentMobility::Movable);
		if (Parent)
		{
			Component->SetupAttachment(Parent);
		}
		Component->SetStaticMesh(BasicShape(ShapeName));
		if (Material)
		{
			Component->SetMaterial(0, Material);
		}
		// Locations are authored in meters; Unreal units are centimeters.
		Component->SetRelativeLocation(Location * 100.0f);
		Component->SetRelativeRotation(Rotation);
		Component->SetRelativeScale3D(Scale);
		Component->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Component->SetCastShadow(bCastShadow);
		Component->RegisterComponent();
		return Component;
	}
}

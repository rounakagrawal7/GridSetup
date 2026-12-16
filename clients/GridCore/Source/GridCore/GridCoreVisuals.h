#pragma once

#include "CoreMinimal.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "GameFramework/Actor.h"
#include "Materials/MaterialInstanceDynamic.h"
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

	inline UStaticMesh* LoadMesh(const FString& AssetPath)
	{
		return LoadObject<UStaticMesh>(nullptr, *AssetPath);
	}

	inline UMaterialInstanceDynamic* MakeGlow(AActor* Owner, UMaterialInterface* BaseMaterial, const FLinearColor& Color)
	{
		if (!Owner || !BaseMaterial)
		{
			return nullptr;
		}
		UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(BaseMaterial, Owner);
		if (MID)
		{
			MID->SetVectorParameterValue(TEXT("GlowColor"), Color);
		}
		return MID;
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

	inline UStaticMeshComponent* AddMesh(
		AActor* Owner,
		USceneComponent* Parent,
		UStaticMesh* Mesh,
		UMaterialInterface* Material,
		const FVector& LocationMeters,
		const FRotator& Rotation = FRotator::ZeroRotator,
		const FVector& Scale = FVector(1.0f),
		bool bCastShadow = false)
	{
		if (!Owner || !Mesh)
		{
			return nullptr;
		}
		UStaticMeshComponent* Component = NewObject<UStaticMeshComponent>(Owner);
		Component->SetMobility(EComponentMobility::Movable);
		if (Parent)
		{
			Component->SetupAttachment(Parent);
		}
		Component->SetStaticMesh(Mesh);
		if (Material)
		{
			Component->SetMaterial(0, Material);
		}
		Component->SetRelativeLocation(LocationMeters * 100.0f);
		Component->SetRelativeRotation(Rotation);
		Component->SetRelativeScale3D(Scale);
		Component->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Component->SetCastShadow(bCastShadow);
		Component->RegisterComponent();
		return Component;
	}

	inline UStaticMeshComponent* AddMeshAsset(
		AActor* Owner,
		USceneComponent* Parent,
		const FString& AssetPath,
		const FVector& LocationMeters,
		const FRotator& Rotation = FRotator::ZeroRotator,
		const FVector& Scale = FVector(1.0f),
		bool bCastShadow = true)
	{
		UStaticMesh* Mesh = LoadMesh(AssetPath);
		if (!Mesh)
		{
			return nullptr;
		}
		return AddMesh(Owner, Parent, Mesh, nullptr, LocationMeters, Rotation, Scale, bCastShadow);
	}

	inline UInstancedStaticMeshComponent* AddInstancedShapes(
		AActor* Owner,
		USceneComponent* Parent,
		const TCHAR* ShapeName,
		UMaterialInterface* Material,
		const TArray<FTransform>& MeterTransforms,
		bool bCastShadow = false)
	{
		if (!Owner || !Material || MeterTransforms.Num() == 0)
		{
			return nullptr;
		}
		UInstancedStaticMeshComponent* Component = NewObject<UInstancedStaticMeshComponent>(Owner);
		Component->SetMobility(EComponentMobility::Movable);
		if (Parent)
		{
			Component->SetupAttachment(Parent);
		}
		Component->SetStaticMesh(BasicShape(ShapeName));
		Component->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Component->SetCastShadow(bCastShadow);
		Component->RegisterComponent();

		TArray<FTransform> Converted;
		Converted.Reserve(MeterTransforms.Num());
		for (const FTransform& Transform : MeterTransforms)
		{
			FTransform Copy = Transform;
			Copy.SetLocation(Transform.GetLocation() * 100.0f);
			Converted.Add(Copy);
		}
		Component->AddInstances(Converted, false, false);
		// Assign the material after instances exist so the instanced render state picks it up.
		Component->SetMaterial(0, Material);
		Component->MarkRenderStateDirty();
		return Component;
	}
}

#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "GridCoreTypes.h"
#include "GridCoreAvatar.generated.h"

class UMaterialInstanceDynamic;
class UPointLightComponent;
class USceneComponent;
class UStaticMeshComponent;

UCLASS()
class GRIDCORE_API AGridCoreAvatar : public AActor
{
	GENERATED_BODY()

public:
	AGridCoreAvatar();

	virtual void BeginPlay() override;
	virtual void Tick(float DeltaSeconds) override;

	void SetMood(EGridCoreMood NewMood);
	EGridCoreMood GetMood() const { return Mood; }

private:
	void BuildAvatar();
	void ApplyMoodVisuals();

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> AvatarRoot;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotA;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotB;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotC;

	UPROPERTY(Transient)
	TObjectPtr<UStaticMeshComponent> CoreOrb;

	UPROPERTY(Transient)
	TObjectPtr<UStaticMeshComponent> Visor;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> GlowMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> RingMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> VisorMID;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> CoreLight;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> OrbitOrbs;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> AvatarShapes;

	EGridCoreMood Mood = EGridCoreMood::Idle;
	float Elapsed = 0.0f;
	bool bBuilt = false;
};

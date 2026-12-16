#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "GridCoreEnvironment.generated.h"

class UMaterialInstanceDynamic;
class UPointLightComponent;
class USceneComponent;
class UStaticMeshComponent;

UCLASS()
class GRIDCORE_API AGridCoreEnvironment : public AActor
{
	GENERATED_BODY()

public:
	AGridCoreEnvironment();

	virtual void BeginPlay() override;
	virtual void Tick(float DeltaSeconds) override;

private:
	void BuildRoom();

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> Shapes;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> DaisRingPivot;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> KeyLight;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> FillLight;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> RimLight;

	float KeyLightBase = 1200.0f;
	float FillLightBase = 700.0f;
	float RimLightBase = 1000.0f;
	float Elapsed = 0.0f;
	bool bBuilt = false;
};

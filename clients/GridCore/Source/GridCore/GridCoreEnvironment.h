#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "GridCoreTypes.h"
#include "GridCoreEnvironment.generated.h"

class UMaterialInstanceDynamic;
class UMaterialInterface;
class UPointLightComponent;
class UProceduralMeshComponent;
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

	static float TerrainHeightMeters(float X, float Y);
	static const TArray<FGridCoreLandmark>& GetLandmarks();
	static FString ZoneAt(const FVector2D& PosMeters);
	static float WorldRadiusMeters() { return 338.0f; }

	void SetCoreMood(EGridCoreMood NewMood);

private:
	void BuildWorld();
	void BuildSkyAndLighting();
	void BuildTerrain();
	void BuildCoreSite();
	void BuildRelayRidge();
	void BuildCrystalBasin();
	void BuildAncientGate();
	void BuildOutpost();
	void BuildWreck();
	void BuildFloatingCity();
	void BuildHorizon();
	void BuildRoutes();
	void BuildScatter();
	void BuildDrones();

	UStaticMeshComponent* AddShape(
		const TCHAR* Shape,
		UMaterialInterface* Material,
		const FVector& LocationM,
		const FRotator& Rotation,
		const FVector& Scale,
		bool bCastShadow = false,
		USceneComponent* Parent = nullptr);
	UPointLightComponent* AddLight(
		const FVector& LocationM,
		float Intensity,
		float RadiusM,
		const FLinearColor& Color,
		USceneComponent* Parent = nullptr);
	UMaterialInstanceDynamic* MakeGlow(const FLinearColor& Color);
	UMaterialInstanceDynamic* MakeBeam(const FLinearColor& Color, float Strength, float Opacity);
	USceneComponent* MakePivot(
		const FString& Name,
		const FVector& LocationM,
		const FRotator& Rotation = FRotator::ZeroRotator,
		USceneComponent* Parent = nullptr);
	void AddRing(
		const FVector& CenterM,
		float RadiusM,
		int32 Segments,
		float Thickness,
		float Height,
		UMaterialInterface* Material,
		USceneComponent* Parent = nullptr);
	void AddLightPylon(
		const FVector& BaseM,
		float HeightM,
		UMaterialInterface* GlowMaterial,
		USceneComponent* Parent = nullptr);

	UPROPERTY(Transient)
	TObjectPtr<UProceduralMeshComponent> Terrain;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> Shapes;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UMaterialInstanceDynamic>> GlowMIDs;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UPointLightComponent>> Lights;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> FloorMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> WallMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> BodyMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> GlowMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> LineMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> TerrainMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> BeamMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> PlanetMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> RockMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInterface> CrystalMat;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CrystalMagenta;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CrystalViolet;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CrystalCyan;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CyanGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> GreenGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> MagentaGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> VioletGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> AmberGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> RedGlow;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> WhiteGlow;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> CoreRingPivotA;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> CoreRingPivotB;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> CoreSigilPivot;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CoreMoodRingMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CoreMoodBeamMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CoreMoodSigilMID;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> CorePulseLight;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RelayRingPivot;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> RelayBeaconLight;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> CityPivot;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> CityBeamMID;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> WreckEmberLight;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> CrystalOrbs;

	UPROPERTY(Transient)
	TArray<TObjectPtr<USceneComponent>> DronePivots;

	FVector CityBaseLocationMeters = FVector::ZeroVector;
	float Elapsed = 0.0f;
	bool bBuilt = false;
	EGridCoreMood CoreMood = EGridCoreMood::Idle;
};

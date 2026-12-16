#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "GridCoreTypes.h"
#include "GridCoreAvatar.generated.h"

class UAnimSequence;
class UMaterialInstanceDynamic;
class UPointLightComponent;
class USceneComponent;
class USkeletalMeshComponent;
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
	bool IsUsingSkeletalMesh() const { return bUsingSkeletalMesh; }

private:
	void BuildAvatar();
	void BuildProceduralFallback();
	void ApplyMoodVisuals();
	UAnimSequence* LoadAnim(const TCHAR* Suffix) const;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> AvatarRoot;

	UPROPERTY(Transient)
	TObjectPtr<USkeletalMeshComponent> AvatarMesh;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotA;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotB;

	UPROPERTY(Transient)
	TObjectPtr<USceneComponent> RingPivotC;

	UPROPERTY(Transient)
	TObjectPtr<UStaticMeshComponent> HaloDisc;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> GlowMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> RingMID;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> VisorMID;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> CoreLight;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> KeyLight;

	UPROPERTY(Transient)
	TObjectPtr<UPointLightComponent> FillLight;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> OrbitOrbs;

	UPROPERTY(Transient)
	TArray<TObjectPtr<UStaticMeshComponent>> AvatarShapes;

	UPROPERTY(Transient)
	TObjectPtr<UAnimSequence> IdleAnim;

	UPROPERTY(Transient)
	TObjectPtr<UAnimSequence> ThinkingAnim;

	UPROPERTY(Transient)
	TObjectPtr<UAnimSequence> SpeakingAnim;

	UPROPERTY(Transient)
	TObjectPtr<UAnimSequence> ErrorAnim;

	UPROPERTY(Transient)
	TObjectPtr<UAnimSequence> CurrentAnim;

	EGridCoreMood Mood = EGridCoreMood::Idle;
	float Elapsed = 0.0f;
	bool bBuilt = false;
	bool bUsingSkeletalMesh = false;
};

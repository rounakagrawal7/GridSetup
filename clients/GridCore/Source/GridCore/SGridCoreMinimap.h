#pragma once

#include "CoreMinimal.h"
#include "Widgets/DeclarativeSyntaxSupport.h"
#include "Widgets/SLeafWidget.h"

class AGridCoreGameMode;
struct FSlateColorBrush;

class SGridCoreMinimap : public SLeafWidget
{
public:
	SLATE_BEGIN_ARGS(SGridCoreMinimap)
		: _GameMode(nullptr)
	{}
		SLATE_ARGUMENT(AGridCoreGameMode*, GameMode)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);

	virtual FVector2D ComputeDesiredSize(float LayoutScaleMultiplier) const override;
	virtual int32 OnPaint(
		const FPaintArgs& Args,
		const FGeometry& AllottedGeometry,
		const FSlateRect& MyCullingRect,
		FSlateWindowElementList& OutDrawElements,
		int32 LayerId,
		const FWidgetStyle& InWidgetStyle,
		bool bParentEnabled) const override;

private:
	TWeakObjectPtr<AGridCoreGameMode> GameMode;
	TSharedPtr<FSlateColorBrush> BackgroundBrush;
	TSharedPtr<FSlateColorBrush> WhiteBrush;
};
